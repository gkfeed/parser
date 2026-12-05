import pytest

from app.parsers.epic_games import EpicFreeGamesFeed

from . import fetch_items  # noqa


@pytest.mark.parametrize(
    "fetch_items",
    [
        {
            "type": "epic:freegames",
            "parser": EpicFreeGamesFeed,
            "url": "https://store.epicgames.com/en-US/free-games",
        }
    ],
    indirect=True,
)
async def test_epic_live_feed(fetch_items):  # noqa: F811
    for item in fetch_items:
        assert item.title
        assert item.link.startswith("https://store.epicgames.com/en-US/")
        assert "until" in item.text
