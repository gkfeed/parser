from datetime import UTC, datetime, timedelta

from app.core.parser_id import ParserId
from app.core.parsers import create_parser
from app.serializers.feed import Feed
from app.services.steam import SteamDeal, SteamPrice, SteamStore


async def test_wishlist_discount_lifecycle(
    monkeypatch, feed_repository, items_repository
):
    feed = await feed_repository.create(
        Feed(
            id=0,
            title="Steam",
            url="https://steamcommunity.com/profiles/76561197972494985/?cc=de",
            type=ParserId.STEAM_WISHLIST,
        )
    )
    end = datetime(2099, 1, 1, tzinfo=UTC)
    price = SteamPrice(
        currency="EUR",
        initial=10000,
        final=8000,
        discount_percent=20,
        initial_formatted="100,00€",
        final_formatted="80,00€",
    )
    first = SteamDeal(620, "Portal 2", price, end)
    deals = [first]

    async def discounts(_store, _wishlist):
        return deals

    monkeypatch.setattr(SteamStore, "discounts", discounts)

    async def poll():
        return await items_repository.add_items_to_feed(
            feed, await create_parser(feed).items
        )

    assert len(await poll()) == 1
    assert await poll() == []
    deals.clear()
    assert await poll() == []
    deals.append(SteamDeal(620, "Portal 2", price, end + timedelta(days=14)))
    assert len(await poll()) == 1
    assert await poll() == []

    items = await items_repository.get_all(feed)
    assert len(items) == 2
    assert {item.link for item in items} == {"https://store.steampowered.com/app/620/"}
    assert all("80,00€ (EUR), was 100,00€" in item.text for item in items)
    assert len({item.text for item in items}) == 2
