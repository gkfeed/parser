import pytest

from app.parsers.rutube import RutubeFeed

from . import fetch_items  # noqa

RUTUBE_FEED_DATA = [
    {
        "type": "rutube",
        "parser": RutubeFeed,
        "url": "https://rutube.ru/channel/639184/",
    }
]


@pytest.mark.parametrize("fetch_items", RUTUBE_FEED_DATA, indirect=True)
async def test_rutube_feed(fetch_items):  # noqa: F811
    assert fetch_items
    for item in fetch_items:
        assert item.title
        assert item.text
        assert item.link.startswith("https://rutube.ru/video/")
