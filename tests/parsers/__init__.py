import json
from collections.abc import Callable
from hashlib import sha256
from typing import TypedDict, cast

import pytest

from app.core.parser_id import ParserId
from app.core.parsers import create_parser
from app.extensions.parsers.base import BaseFeed
from app.extensions.parsers.hash import ItemsHashExtension
from app.parsers import PARSERS
from app.serializers.feed import Feed, Item


class FeedData(TypedDict):
    type: str
    parser: type[BaseFeed]
    url: str


def check_item_hashes(cache: pytest.Cache, feed: Feed, items: list[Item]) -> None:
    feed_key = sha256(json.dumps([feed.type, feed.url]).encode()).hexdigest()
    cache_key = f"parser_item_hashes/v1/{feed_key}"
    snapshots = [item.model_dump(mode="json") for item in items]
    cache.set(f"{cache_key}/latest", {"feed": feed.model_dump(), "items": snapshots})

    hashes = [item.hash for item in items if item.hash is not None]
    assert len(hashes) == len(items), f"Missing hashes for {feed.url}"
    assert len(hashes) == len(set(hashes)), f"Duplicate item hashes for {feed.url}"

    history = cache.get(f"{cache_key}/history", {})
    for item, snapshot in zip(items, snapshots, strict=True):
        identity = json.dumps([item.title, item.link, item.text])
        previous = history.get(identity)
        assert previous is None or previous["hash"] == item.hash, (
            f"Item hash changed for {feed.url}: {previous!r} -> {snapshot!r}"
        )
        history.setdefault(identity, snapshot)

    cache.set(f"{cache_key}/history", history)


@pytest.fixture
async def fetch_items(request, cache: pytest.Cache, monkeypatch: pytest.MonkeyPatch):
    raw_feed_data = getattr(request, "param", None)
    feed_data: FeedData | None = None
    if isinstance(raw_feed_data, dict):
        feed_data = cast("FeedData", raw_feed_data)
    elif raw_feed_data is not None:
        factory = cast("Callable[[], FeedData]", raw_feed_data)
        feed_data = factory()

    if feed_data is None:
        return []

    feed = Feed(
        id=1,
        title=feed_data["type"],
        type=ParserId(feed_data["type"]),
        url=feed_data["url"],
    )
    if feed_data["parser"] is not PARSERS[feed.type]:
        monkeypatch.setitem(PARSERS, feed.type, feed_data["parser"])

    parser = create_parser(feed)
    items = await parser.items
    if isinstance(parser, ItemsHashExtension):
        items = await parser.apply_hashes(items)
    check_item_hashes(cache, feed, items)
    return items
