from datetime import UTC, datetime, timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.core.parser_id import ParserId
from app.serializers.feed import Feed
from app.serializers.steam import SteamOffer, SteamPrice, SteamWishlistObservation
from app.services.repositories.steam_wishlist import SteamWishlistRepository


def _offer(name: str, discount: int) -> SteamOffer:
    return SteamOffer(
        name=name,
        price=SteamPrice(
            currency="EUR",
            initial=10000,
            final=10000 - 100 * discount,
            discount_percent=discount,
            initial_formatted="100,00€",
            final_formatted=f"{100 - discount},00€",
        ),
    )


@pytest.fixture
async def repository(session_factory):
    async with FakeAsyncRedis() as redis:
        yield SteamWishlistRepository(session_factory, redis)


async def test_wishlist_discount_lifecycle(
    repository, feed_repository, items_repository
):
    feed = await feed_repository.create(
        Feed(
            id=0,
            title="Steam",
            url="https://steamcommunity.com/profiles/76561197972494985/?cc=de",
            type=ParserId.STEAM_WISHLIST,
        )
    )
    start = datetime(2026, 11, 30, tzinfo=UTC)

    async def poll(index: int, offers: dict[int, SteamOffer | None]) -> int:
        return await repository.record(
            feed,
            SteamWishlistObservation(
                country="DE",
                observed_at=start + timedelta(hours=index),
                offers=offers,
            ),
        )

    initial: dict[int, SteamOffer | None] = {
        620: _offer("Portal 2", 1),
        440: _offer("Team Fortress 2", 20),
    }
    assert await poll(1, initial) == 1
    assert await poll(1, initial) == 0
    assert await poll(2, {620: None, 440: initial[440]}) == 0
    assert await poll(3, initial) == 0
    assert await poll(4, {620: _offer("Portal 2", 6)}) == 0
    assert await poll(5, {620: _offer("Portal 2", 11)}) == 1
    assert await poll(6, {620: _offer("Portal 2", 0)}) == 0
    assert await poll(7, {620: _offer("Portal 2", 11)}) == 1
    assert await poll(6, {620: _offer("Portal 2", 0)}) == 0
    assert await poll(8, {620: _offer("Portal 2", 11)}) == 0

    digest, improvement, next_sale = sorted(
        await items_repository.get_all(feed), key=lambda item: item.date
    )
    assert "Team Fortress 2" in digest.text
    assert "99,00€ (EUR), was 100,00€" in digest.text
    assert improvement.title == next_sale.title
    assert improvement.text == next_sale.text
    assert next_sale.link == "https://store.steampowered.com/app/620/"
