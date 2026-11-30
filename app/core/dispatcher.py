import asyncio
import random
from collections.abc import Collection, Mapping
from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog
from structlog.contextvars import bound_contextvars

from app.core.parser_id import ParserId
from app.extensions.parsers.base import BaseFeed
from app.models.feed_parser import FeedParser
from app.parsers import PARSERS
from app.serializers.feed import Feed, FeedResult, Item
from app.services.broker import (
    BrokerFeedUnavailable,
    BrokerNoWorker,
    BrokerService,
)
from app.services.repositories.steam_wishlist import SteamWishlistRepository

logger = structlog.get_logger(__name__)


class FeedParserRepositoryProtocol(Protocol):
    async def upsert(self, feed_id: int, valid_for: datetime) -> FeedParser: ...


class FeedRepositoryProtocol(Protocol):
    async def get_eligible(self, parser_types: Collection[ParserId]) -> list[Feed]: ...


class ItemsRepositoryProtocol(Protocol):
    async def add_items_to_feed(self, feed: Feed, items: list[Item]) -> list[Item]: ...


class Dispatcher:
    _failure_backoffs = (
        timedelta(minutes=15),
        timedelta(hours=1),
        timedelta(hours=6),
        timedelta(hours=24),
    )

    def __init__(
        self,
        broker: BrokerService,
        feed_parser_repository: FeedParserRepositoryProtocol,
        feed_repository: FeedRepositoryProtocol,
        items_repository: ItemsRepositoryProtocol,
        parsers: Mapping[ParserId, type[BaseFeed]]
        | Mapping[str, type[BaseFeed]] = PARSERS,
        broker_wait_timeout: int = 300,
        steam_wishlist_repository: SteamWishlistRepository | None = None,
    ):
        self.broker = broker
        self.feed_parser_repository = feed_parser_repository
        self.feed_repository = feed_repository
        self.items_repository = items_repository
        self.parsers = {
            ParserId(parser_id): parser for parser_id, parser in parsers.items()
        }
        self.broker_wait_timeout = broker_wait_timeout
        self.steam_wishlist_repository = steam_wishlist_repository
        self._failure_counts: dict[int, int] = {}

    async def dispatch(self):
        feeds = await self.feed_repository.get_eligible(self.parsers.keys())
        async with asyncio.TaskGroup() as tg:
            for feed in feeds:
                tg.create_task(self._fetch_feed_items(feed))
                await asyncio.sleep(1)

    async def _fetch_feed_items(self, feed: Feed) -> None:
        with bound_contextvars(feed_id=feed.id, parser=feed.type):
            await self._fetch_feed_items_with_context(feed)

    async def _fetch_feed_items_with_context(self, feed: Feed) -> None:
        parser_cls = self.parsers.get(feed.type)
        if not parser_cls:
            return

        try:
            result = await self._request_items_from_broker(feed)
            if feed.type == ParserId.STEAM_WISHLIST and result.steam_wishlist is None:
                raise ValueError("Steam wishlist worker did not return a snapshot")
        except BrokerNoWorker as exc:
            next_retry = datetime.now(UTC) + timedelta(minutes=1)
            await self.feed_parser_repository.upsert(feed.id, next_retry)
            logger.warning(
                "feed_broker_wait_deadline",
                feed_id=feed.id,
                broker_task_id=exc.task_id,
                claim_state="pending",
                recovery_action="reuse_task_on_retry",
                next_retry=next_retry.isoformat(),
            )
            return
        except BrokerFeedUnavailable as exc:
            logger.warning("feed_unavailable", reason=exc.reason)
            if exc.retry_at is None:
                await self._schedule_failure(feed.id)
                return
            next_retry = max(exc.retry_at, datetime.now(UTC) + timedelta(seconds=1))
            await self.feed_parser_repository.upsert(feed.id, next_retry)
            logger.info(
                "feed_retry_scheduled",
                reason=exc.reason,
                next_retry=next_retry.isoformat(),
            )
            return
        except Exception:
            # This boundary only covers broker I/O and result validation.
            # Database writes, including failure scheduling, must still raise.
            logger.exception("feed_dispatch_failed")
            await self._schedule_failure(feed.id)
            return

        items = result.items
        received = len(items)
        if feed.type == ParserId.STEAM_WISHLIST and result.steam_wishlist is not None:
            if self.steam_wishlist_repository is None:
                raise RuntimeError("Steam wishlist repository is not configured")
            saved = await self.steam_wishlist_repository.record(
                feed, result.steam_wishlist
            )
            logger.info(
                "steam_wishlist_observed",
                games=len(result.steam_wishlist.offers),
                items=saved,
            )

        if items:
            delta = getattr(
                parser_cls, "_cache_storage_time_if_success", timedelta(days=1)
            )
            items = await self.items_repository.add_items_to_feed(feed, items)
        else:
            delta = getattr(parser_cls, "_cache_storage_time", timedelta(hours=1))

        now = datetime.now(UTC)
        if result.retry_at is None:
            new_valid_for = now + delta
        else:
            new_valid_for = max(result.retry_at, now + timedelta(seconds=1))
            logger.info(
                "feed_retry_scheduled",
                reason="parser_requested_retry",
                next_retry=new_valid_for.isoformat(),
            )
        await self.feed_parser_repository.upsert(feed.id, new_valid_for)
        self._failure_counts.pop(feed.id, None)
        logger.info("feed_items_received", received=received, returned=len(items))

    async def _schedule_failure(self, feed_id: int) -> None:
        failure_count = self._failure_counts.get(feed_id, 0) + 1
        backoff = self._failure_backoffs[
            min(failure_count, len(self._failure_backoffs)) - 1
        ]
        jittered_backoff = backoff * random.uniform(0.9, 1.1)
        next_retry = datetime.now(UTC) + jittered_backoff
        await self.feed_parser_repository.upsert(feed_id, next_retry)
        self._failure_counts[feed_id] = failure_count
        logger.warning(
            "feed_retry_scheduled",
            failure_count=failure_count,
            next_retry=next_retry.isoformat(),
        )

    async def _request_items_from_broker(self, feed: Feed) -> FeedResult:
        items_json = await self.broker.put_and_wait_for_result(
            feed.type.task_name,
            (feed.model_dump_json(),),
            timeout=self.broker_wait_timeout,
            task_key=f"feed:{feed.id}",
        )

        return FeedResult.model_validate_json(items_json)
