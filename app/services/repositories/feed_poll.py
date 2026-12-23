from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.models.feed_poll import FeedPollEvent, FeedPollState
from app.serializers.feed import Feed
from app.serializers.feed_poll import describe_poll_failure

from ._base import BaseRepository

FAILURE_THRESHOLD = 3


class FeedPollRepository(BaseRepository):
    async def record_success(self, feed: Feed) -> None:
        now = datetime.now(UTC)
        success = {
            "consecutive_failures": 0,
            "last_polled_at": now,
            "last_success_at": now,
        }
        async with self._session_factory() as session, session.begin():
            failures = await session.scalar(
                select(FeedPollState.consecutive_failures)
                .where(FeedPollState.feed_id == feed.id)
                .with_for_update()
            )
            await session.execute(
                insert(FeedPollState)
                .values(feed_id=feed.id, **success)
                .on_conflict_do_update(
                    index_elements=[FeedPollState.feed_id], set_=success
                )
            )
            if failures is None or failures < FAILURE_THRESHOLD:
                return
            session.add(
                FeedPollEvent(
                    feed_id=feed.id,
                    feed_title=feed.title,
                    kind="recovered",
                    occurred_at=now,
                )
            )

    async def record_failure(
        self, feed: Feed, reason: str, started_at: datetime
    ) -> None:
        now = datetime.now(UTC)
        async with self._session_factory() as session, session.begin():
            result = await session.execute(
                insert(FeedPollState)
                .values(feed_id=feed.id, consecutive_failures=1, last_polled_at=now)
                .on_conflict_do_update(
                    index_elements=[FeedPollState.feed_id],
                    set_={
                        "consecutive_failures": FeedPollState.consecutive_failures + 1,
                        "last_polled_at": now,
                    },
                    # Overlapping polls from parallel dispatchers count once.
                    where=FeedPollState.last_polled_at < started_at,
                )
                .returning(
                    FeedPollState.consecutive_failures, FeedPollState.last_success_at
                )
            )
            state = result.one_or_none()
            if state is None or state.consecutive_failures != FAILURE_THRESHOLD:
                return
            session.add(
                FeedPollEvent(
                    feed_id=feed.id,
                    feed_title=feed.title,
                    kind="failed",
                    occurred_at=now,
                    reason=describe_poll_failure(reason),
                    last_success_at=state.last_success_at,
                )
            )
