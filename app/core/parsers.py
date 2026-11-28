from collections.abc import Mapping

from app.core.parser_id import ParserId
from app.extensions.parsers.base import BaseFeed
from app.parsers import PARSERS
from app.serializers.feed import Feed, Item


def create_parser(
    feed: Feed, parsers: Mapping[ParserId, type[BaseFeed]] = PARSERS
) -> BaseFeed:
    parser = parsers.get(feed.type)
    if parser is None:
        raise ValueError(f"No parser found for feed type: {feed.type}")
    return parser(feed)


class FeedParsingContext:
    """Compatibility for integration fixtures."""

    def __init__(self) -> None:
        self._parsers: dict[ParserId, type[BaseFeed]] = {}

    def register_parser(self, parser_id: ParserId | str, parser: type[BaseFeed]):
        self._parsers[ParserId(parser_id)] = parser

    def get_parser_initial_data(self, feed: Feed) -> dict:
        return {}

    async def execute_parser(self, feed: Feed, data: dict) -> list[Item]:
        if data:
            raise ValueError("Parser data is no longer supported; use typed fields")
        return await create_parser(feed, self._parsers).items
