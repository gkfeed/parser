from abc import abstractmethod
from datetime import timedelta
from typing import ClassVar, final

from structlog.contextvars import bound_contextvars

from app.core.worker_kind import WorkerKind
from app.serializers.feed import Feed, FeedResult, Item


class BaseFeed:
    worker_kind = WorkerKind.HTTP
    empty_result_delay: ClassVar[timedelta] = timedelta(hours=1)
    success_result_delay: ClassVar[timedelta] = timedelta(days=1)

    def __init__(self, feed: Feed, data: dict) -> None:
        self.feed = feed
        self.data = data

    @property
    @final
    async def items(self) -> list[Item]:
        with bound_contextvars(feed_id=self.feed.id, parser=self.feed.type):
            return await self._parse_items()

    def build_result(self, items: list[Item]) -> FeedResult:
        return FeedResult(items=items, retry_at=self.data.get("retry_at"))

    @abstractmethod
    async def _parse_items(self) -> list[Item]:
        pass
