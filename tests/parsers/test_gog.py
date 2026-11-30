import pytest

from app.parsers.gog import GogFreeFeed

from . import fetch_items  # noqa


@pytest.mark.parametrize(
    "fetch_items",
    [{"type": "gog:free", "parser": GogFreeFeed, "url": "https://www.gog.com/en/"}],
    indirect=True,
)
async def test_gog_free_feed(fetch_items):  # noqa: F811
    for item in fetch_items:
        assert item.title
        assert item.link.startswith("https://www.gog.com/en/game/")
