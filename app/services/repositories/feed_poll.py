from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feed import Feed as FeedModel
from app.models.feed_parser import FeedParser
from app.models.feed_poll import FeedPollEvent, FeedPollState
from app.serializers.feed import Feed, Item

from ._base import BaseRepository
from .feed_parser import FeedParserRepository
from .item import ItemsRepository

FAILURE_THRESHOLD = 3


@dataclass(frozen=True)
class FeedPoll:
    lease_id: UUID
    broker_task_id: str | None
    consecutive_failures: int
    started_at: datetime


class FeedPollRepository(BaseRepository):
    def __init__(
        self,
        session_factory: Callable[[], AsyncSession],
        items_repository: ItemsRepository,
    ) -> None:
        super().__init__(session_factory)
        self._items_repository = items_repository

    async def claim(self, feed_id: int, lease_duration: timedelta) -> FeedPoll | None:
        async with self._session_factory() as session, session.begin():
            await session.execute(
                insert(FeedPollState)
                .from_select(
                    [FeedPollState.feed_id],
                    select(FeedModel.id).where(FeedModel.id == feed_id),
                )
                .on_conflict_do_nothing(index_elements=[FeedPollState.feed_id])
            )
            state = (
                await session.scalars(
                    select(FeedPollState)
                    .where(FeedPollState.feed_id == feed_id)
                    .with_for_update()
                )
            ).one_or_none()
            if state is None:
                return None
            now = datetime.now(UTC)
            if state.lease_until and state.lease_until.replace(tzinfo=UTC) > now:
                return None

            # Recheck the schedule after obtaining the lock. Another dispatcher
            # may have finished the poll since this feed was selected.
            due = await session.scalar(
                select(FeedParser.next_run_at).where(FeedParser.feed_id == feed_id)
            )
            if due and due.replace(tzinfo=UTC) >= now:
                return None

            lease_id = uuid4()
            state.lease_id = lease_id
            state.lease_until = now + lease_duration
            return FeedPoll(
                lease_id=lease_id,
                broker_task_id=state.broker_task_id,
                consecutive_failures=state.consecutive_failures,
                started_at=(state.broker_task_started_at or now).replace(tzinfo=UTC),
            )

    async def remember_task(self, feed_id: int, poll: FeedPoll, task_id: str) -> bool:
        async with self._session_factory() as session, session.begin():
            updated = await session.scalar(
                update(FeedPollState)
                .where(
                    FeedPollState.feed_id == feed_id,
                    FeedPollState.lease_id == poll.lease_id,
                )
                .values(broker_task_id=task_id, broker_task_started_at=poll.started_at)
                .returning(FeedPollState.feed_id)
            )
            return updated is not None

    async def finish(
        self,
        feed: Feed,
        poll: FeedPoll,
        next_run_at: datetime,
        *,
        seed_at: datetime | None = None,
        items: list[Item] | None = None,
        failure_reason: str | None = None,
        keep_task: bool = False,
    ) -> list[Item] | None:
        async with self._session_factory() as session, session.begin():
            state = await session.scalar(
                update(FeedPollState)
                .where(
                    FeedPollState.feed_id == feed.id,
                    FeedPollState.lease_id == poll.lease_id,
                )
                .values(lease_id=None, lease_until=None)
                .returning(FeedPollState)
            )
            if state is None:
                return None

            if not keep_task:
                state.broker_task_id = None
                state.broker_task_started_at = None
            event = self._record_outcome(feed, state, items is not None, failure_reason)
            if event is not None:
                session.add(event)
            saved_items: list[Item] = []
            if items is not None:
                saved_items, _ = await self._items_repository.stage_items(
                    session, feed.id, items, seed_at=seed_at
                )
            await FeedParserRepository.write_schedule(session, feed.id, next_run_at)
            return saved_items

    @staticmethod
    def _record_outcome(
        feed: Feed, state: FeedPollState, success: bool, failure_reason: str | None
    ) -> FeedPollEvent | None:
        now = datetime.now(UTC)
        if success:
            was_failing = state.consecutive_failures >= FAILURE_THRESHOLD
            state.consecutive_failures = 0
            state.last_success_at = now
            if was_failing:
                return FeedPollEvent(
                    feed_id=feed.id,
                    feed_title=feed.title,
                    kind="recovered",
                    occurred_at=now,
                )
        if failure_reason is not None:
            state.consecutive_failures = min(
                state.consecutive_failures + 1, FAILURE_THRESHOLD + 1
            )
            if state.consecutive_failures == FAILURE_THRESHOLD:
                return FeedPollEvent(
                    feed_id=feed.id,
                    feed_title=feed.title,
                    kind="failed",
                    occurred_at=now,
                    reason=failure_reason,
                    last_success_at=state.last_success_at,
                )
        return None
