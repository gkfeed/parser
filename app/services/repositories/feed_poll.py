from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feed_poll import FeedPollEvent, FeedPollState
from app.serializers.feed import Feed
from app.serializers.feed_poll import describe_poll_failure

from ._base import BaseRepository

FAILURE_THRESHOLD = 3


class FeedPollRepository(BaseRepository):
    """Assumes a single dispatcher, which never polls a feed concurrently."""

    async def record_success(self, feed: Feed) -> None:
        now = datetime.now(UTC)
        async with self._session_factory() as session, session.begin():
            state = await self._get_or_add_state(session, feed.id)
            if state.consecutive_failures >= FAILURE_THRESHOLD:
                session.add(
                    FeedPollEvent(
                        feed_id=feed.id,
                        feed_title=feed.title,
                        kind="recovered",
                        occurred_at=now,
                    )
                )
            state.consecutive_failures = 0
            state.last_success_at = now

    async def record_failure(self, feed: Feed, reason: str) -> None:
        async with self._session_factory() as session, session.begin():
            state = await self._get_or_add_state(session, feed.id)
            state.consecutive_failures += 1
            if state.consecutive_failures != FAILURE_THRESHOLD:
                return
            session.add(
                FeedPollEvent(
                    feed_id=feed.id,
                    feed_title=feed.title,
                    kind="failed",
                    occurred_at=datetime.now(UTC),
                    reason=describe_poll_failure(reason),
                    last_success_at=state.last_success_at,
                )
            )

    @staticmethod
    async def _get_or_add_state(session: AsyncSession, feed_id: int) -> FeedPollState:
        state = await session.get(FeedPollState, feed_id)
        if state is None:
            state = FeedPollState(feed_id=feed_id, consecutive_failures=0)
            session.add(state)
        return state
