import pytest

from app.parsers.boosty import BoostyFeed

from . import fetch_items  # noqa: F401

BOOSTY_FEED_DATA = {
    "type": "boosty",
    "parser": BoostyFeed,
    "url": "https://boosty.to/2hidden",
}


@pytest.mark.parametrize("fetch_items", [BOOSTY_FEED_DATA], indirect=True)
async def test_boosty_feed(fetch_items):  # noqa: F811
    assert fetch_items
    for item in fetch_items:
        assert item.title
        assert item.date.tzinfo is not None
        assert item.link.startswith("https://boosty.to/2hidden/posts/")
