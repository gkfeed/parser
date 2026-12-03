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
    result = parser.build_result(await parser.items)
    observation = result.steam_wishlist

    assert observation is not None
    assert observation.country == "DE"
    assert any(
        offer.price.currency == "EUR" for offer in observation.offers.values() if offer
    )
