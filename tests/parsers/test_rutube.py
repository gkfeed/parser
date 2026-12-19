import pytest

from app.extensions.parsers.exceptions import FeedUnavailable
from app.parsers.rutube import RutubeFeed
from app.serializers.feed import Feed

from . import fetch_items  # noqa

RUTUBE_FEED_DATA = [
    {"type": "rutube", "parser": RutubeFeed, "url": url}
    for url in (
        "https://rutube.ru/channel/639184/",
        "https://rutube.ru/video/person/313878/?view=all",
        "https://rutube.ru/u/rutube/videos/",
    )
]

EMPTY_RUTUBE_FEED_DATA = {
    "type": "rutube",
    "parser": RutubeFeed,
    "url": "https://rutube.ru/channel/23433230/",
}


@pytest.mark.parametrize("fetch_items", RUTUBE_FEED_DATA, indirect=True)
async def test_rutube_feed(fetch_items):  # noqa: F811
    assert fetch_items
    assert len(fetch_items) <= 20
    assert len({item.link for item in fetch_items}) == len(fetch_items)
    for item in fetch_items:
        assert item.title
        assert item.text
        assert item.date.tzinfo is not None
        assert item.link.startswith("https://rutube.ru/video/")


@pytest.mark.parametrize("fetch_items", [EMPTY_RUTUBE_FEED_DATA], indirect=True)
async def test_rutube_empty_feed(fetch_items):  # noqa: F811
    assert fetch_items == []


@pytest.mark.integration
async def test_rutube_missing_channel():
    feed = Feed(
        id=1,
        title="rutube",
        type="rutube",
        url="https://rutube.ru/channel/999999999999/",
    )
    with pytest.raises(FeedUnavailable):
        await RutubeFeed(feed).items
