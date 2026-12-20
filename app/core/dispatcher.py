import asyncio
import random
from collections.abc import Collection, Mapping
from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog
from pydantic import ValidationError
from structlog.contextvars import bound_contextvars

from app.core.parser_id import ParserId
from app.extensions.parsers.base import BaseFeed
from app.models.feed_parser import FeedParser
from app.parsers import PARSERS, ParserConfig
from app.serializers.feed import Feed, FeedResult, Item
from app.serializers.feed_poll import describe_poll_failure
from app.services.broker import (
    BrokerFeedUnavailable,
    BrokerNoWorker,
    BrokerService,
    BrokerTaskFinished,
)
from app.services.repositories.feed_poll import FeedPoll, FeedPollRepository
from app.services.youtube.search import is_youtube_search_url

logger = structlog.get_logger(__name__)

_ENQUEUE_TIMEOUT_SECONDS = 15
_RESULT_GRACE_SECONDS = 10
_LEASE_GRACE_SECONDS = 20


class FeedParserRepositoryProtocol(Protocol):
    async def upsert(self, feed_id: int, next_run_at: datetime) -> FeedParser: ...


class FeedRepositoryProtocol(Protocol):
    async def get_eligible(self, parser_types: Collection[ParserId]) -> list[Feed]: ...


class ItemsRepositoryProtocol(Protocol):
    async def add_items_to_feed(
        self, feed: Feed, items: list[Item], *, seed_at: datetime | None = None
    ) -> list[Item]: ...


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
        feed_poll_repository: FeedPollRepository | None = None,
    ):
        self.broker = broker
        self.feed_parser_repository = feed_parser_repository
        self.feed_repository = feed_repository
        self.items_repository = items_repository
        self.parsers = {
            ParserId(parser_id): parser for parser_id, parser in parsers.items()
        }
        self.broker_wait_timeout = broker_wait_timeout
        self._result_timeout = broker_wait_timeout + _RESULT_GRACE_SECONDS
        self._poll_lease_duration = timedelta(
            seconds=_ENQUEUE_TIMEOUT_SECONDS
            + self._result_timeout
            + _LEASE_GRACE_SECONDS
        )
        self.feed_poll_repository = feed_poll_repository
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

        started_at = datetime.now(UTC)
        poll = None
        task_id = None
        if self.feed_poll_repository is not None:
            poll = await self.feed_poll_repository.claim(
                feed.id, self._poll_lease_duration
            )
            if poll is None:
                return
            started_at = poll.started_at
            task_id = poll.broker_task_id or await self._enqueue_poll(feed, poll)
            if task_id is None:
                return

        try:
            result = await self._request_items_from_broker(feed, task_id)
        except BrokerNoWorker as exc:
            next_retry = datetime.now(UTC) + timedelta(minutes=1)
            await self._finish_poll(feed, poll, next_retry, keep_task=True)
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
            reason = describe_poll_failure(exc.reason)
            logger.warning("feed_unavailable", reason=reason)
            if exc.retry_at is None:
                await self._schedule_failure(feed, poll, failure_reason=reason)
                return
            next_retry = max(exc.retry_at, datetime.now(UTC) + timedelta(seconds=1))
            await self._finish_poll(feed, poll, next_retry, failure_reason=reason)
            logger.info(
                "feed_retry_scheduled",
                reason=reason,
                next_retry=next_retry.isoformat(),
            )
            return
        except Exception as exc:
            # This boundary only covers broker I/O and result validation.
            # Database writes, including failure scheduling, must still raise.
            logger.exception("feed_dispatch_failed")
            keep_task = not isinstance(exc, (BrokerTaskFinished, ValidationError))
            await self._schedule_failure(feed, poll, keep_task=keep_task)
            return

        items = result.items
        received = len(items)
        policy = ParserConfig(feed.type, parser_cls).scheduling_policy
        delta = policy.delay_for_result(has_items=bool(items))
        seed_at = (
            started_at
            if feed.type == ParserId.YT and is_youtube_search_url(feed.url)
            else None
        )
        if poll is None and seed_at is not None:
            items = await self.items_repository.add_items_to_feed(
                feed, items, seed_at=seed_at
            )
        elif poll is None and items:
            items = await self.items_repository.add_items_to_feed(feed, items)

        now = datetime.now(UTC)
        if result.retry_at is None:
            next_run_at = now + delta
        else:
            next_run_at = max(result.retry_at, now + timedelta(seconds=1))
            logger.info(
                "feed_retry_scheduled",
                reason="parser_requested_retry",
                next_retry=next_run_at.isoformat(),
            )
        saved = await self._finish_poll(
            feed, poll, next_run_at, items=items, seed_at=seed_at
        )
        if saved is not None:
            self._failure_counts.pop(feed.id, None)
            logger.info("feed_items_received", received=received, returned=len(saved))

    async def _schedule_failure(
        self,
        feed: Feed,
        poll: FeedPoll | None,
        *,
        failure_reason: str | None = None,
        keep_task: bool = False,
    ) -> None:
        if poll is not None and failure_reason is not None:
            failure_count = poll.consecutive_failures + 1
        else:
            failure_count = self._failure_counts.get(feed.id, 0) + 1
        backoff = self._failure_backoffs[
            min(failure_count, len(self._failure_backoffs)) - 1
        ]
        jittered_backoff = backoff * random.uniform(0.9, 1.1)
        next_retry = datetime.now(UTC) + jittered_backoff
        saved = await self._finish_poll(
            feed, poll, next_retry, failure_reason=failure_reason, keep_task=keep_task
        )
        if saved is None:
            return
        if poll is None or failure_reason is None:
            self._failure_counts[feed.id] = failure_count
        logger.warning(
            "feed_retry_scheduled",
            failure_count=failure_count,
            next_retry=next_retry.isoformat(),
        )

    async def _finish_poll(
        self,
        feed: Feed,
        poll: FeedPoll | None,
        next_run_at: datetime,
        *,
        seed_at: datetime | None = None,
        items: list[Item] | None = None,
        failure_reason: str | None = None,
        keep_task: bool = False,
    ) -> list[Item] | None:
        if poll is not None and self.feed_poll_repository is not None:
            return await self.feed_poll_repository.finish(
                feed,
                poll,
                next_run_at,
                items=items,
                seed_at=seed_at,
                failure_reason=failure_reason,
                keep_task=keep_task,
            )

        await self.feed_parser_repository.upsert(feed.id, next_run_at)
        return items or []

    async def _enqueue_poll(self, feed: Feed, poll: FeedPoll) -> str | None:
        assert self.feed_poll_repository is not None
        try:
            async with asyncio.timeout(_ENQUEUE_TIMEOUT_SECONDS):
                task_id = await self.broker.enqueue(
                    feed.type.task_name, (feed.model_dump_json(),)
                )
        except Exception:
            logger.exception("feed_enqueue_failed")
            await self._schedule_failure(feed, poll)
            return None

        if await self.feed_poll_repository.remember_task(feed.id, poll, task_id):
            return task_id
        return None

    async def _request_items_from_broker(
        self, feed: Feed, task_id: str | None = None
    ) -> FeedResult:
        if task_id is None:
            result = await self.broker.put_and_wait_for_result(
                feed.type.task_name,
                (feed.model_dump_json(),),
                timeout=self.broker_wait_timeout,
                task_key=f"feed:{feed.id}",
            )
        else:
            async with asyncio.timeout(self._result_timeout):
                result = await self.broker.wait_for_result(
                    task_id, self.broker_wait_timeout
                )
        return FeedResult.model_validate_json(result)
