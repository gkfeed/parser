import pytest

from app.core.parser_id import ParserId
from app.core.parsers import create_parser
from app.serializers.feed import Feed


@pytest.mark.integration
async def test_read_public_steam_profile_wishlist():
    feed = Feed(
        id=1,
        title="Steam wishlist",
        url="https://steamcommunity.com/profiles/76561197972494985/?cc=de",
        type=ParserId.STEAM_WISHLIST,
    )
    parser = create_parser(feed)
    items = await parser.items

    assert any("(EUR)" in item.text and "Ends " in item.text for item in items)
    assert all(
        item.hash and item.link.startswith("https://store.steampowered.com/app/")
        for item in items
    )
