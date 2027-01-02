from abc import abstractmethod
from datetime import datetime, timedelta
from typing import ClassVar, final

from structlog.contextvars import bound_contextvars

from app.core.worker_kind import WorkerKind
from app.serializers.feed import Feed, Item


class BaseFeed:
    worker_kind = WorkerKind.HTTP
    empty_result_delay: ClassVar[timedelta] = timedelta(hours=1)
    success_result_delay: ClassVar[timedelta] = timedelta(days=1)
    # Set this for sources that may answer "empty" when they are failing.
    empty_results_before_error_item: ClassVar[int | None] = None

    # How many links of recent items to receive in `feed.context`. They may be
    # missing, so a parser must also work without them.
    context_item_links: ClassVar[int] = 0

    def __init__(self, feed: Feed) -> None:
        self.feed = feed
        self.retry_at: datetime | None = None

    @property
    @final
    async def items(self) -> list[Item]:
        with bound_contextvars(feed_id=self.feed.id, parser=self.feed.type):
            return await self._parse_items()

    @abstractmethod
    async def _parse_items(self) -> list[Item]:
        pass
