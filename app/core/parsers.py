from app.extensions.parsers.base import BaseFeed
from app.parsers import PARSERS
from app.serializers.feed import Feed


def create_parser(feed: Feed) -> BaseFeed:
    parser = PARSERS.get(feed.type)
    if parser is None:
        raise ValueError(f"No parser found for feed type: {feed.type}")
    return parser(feed)
