import pytest

from app.parsers.gog import GogFreeFeed

from . import fetch_items  # noqa

GOG_FREE_FEED_DATA = {
    "type": "gog:free",
    "parser": GogFreeFeed,
    "url": "https://www.gog.com/en/",
}


@pytest.mark.parametrize("fetch_items", [GOG_FREE_FEED_DATA], indirect=True)
async def test_gog_free_feed(fetch_items):  # noqa: F811
    assert all(
        item.title and item.link.startswith("https://www.gog.com/en/game/")
        for item in fetch_items
    )
