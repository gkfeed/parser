import pytest

from app.parsers.steam_popular_new import SteamPopularNewFeed

from . import fetch_items  # noqa: F401


@pytest.mark.parametrize(
    "fetch_items",
    [
        {
            "type": "steam:popular-new",
            "parser": SteamPopularNewFeed,
            "url": "https://store.steampowered.com/?cc=DE#tab_newreleases_content_trigger",
        },
    ],
    indirect=True,
)
async def test_steam_popular_new_live_feed(fetch_items):  # noqa: F811
    assert fetch_items
    for item in fetch_items:
        assert item.title
        assert item.link.startswith("https://store.steampowered.com/")
        assert "?" not in item.link
        assert item.date.tzinfo is not None
    assert any("€" in item.text and "DE" in item.text for item in fetch_items)
