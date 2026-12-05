import pytest

from app.parsers.steam_wishlist import SteamWishlistFeed

from . import fetch_items  # noqa


@pytest.mark.parametrize(
    "fetch_items",
    [
        {
            "type": "steam:wishlist",
            "parser": SteamWishlistFeed,
            "url": "https://steamcommunity.com/profiles/76561197972494985/?cc=de",
        }
    ],
    indirect=True,
)
async def test_steam_wishlist_feed(fetch_items):  # noqa: F811
    assert any("(EUR)" in item.text and "Ends " in item.text for item in fetch_items)
    for item in fetch_items:
        assert item.link.startswith("https://store.steampowered.com/app/")
