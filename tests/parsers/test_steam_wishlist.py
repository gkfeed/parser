import pytest

from app.core.parser_id import ParserId
from app.parsers import PARSERS
from app.serializers.feed import Feed, FeedResult


@pytest.mark.integration
async def test_read_public_steam_profile_wishlist():
    feed = Feed(
        id=1,
        title="Steam wishlist",
        url="https://steamcommunity.com/profiles/76561197972494985/?cc=de",
        type=ParserId.STEAM_WISHLIST,
    )
    parser = PARSERS[feed.type](feed, {})
    result = FeedResult(
        items=await parser.items, steam_wishlist=parser.data["steam_wishlist"]
    )
    observation = result.steam_wishlist

    assert observation is not None
    assert observation.country == "DE"
    assert any(
        offer.price.currency == "EUR" for offer in observation.offers.values() if offer
    )
