from collections.abc import Callable
from datetime import datetime
from html import escape
from itertools import batched

from pydantic import AwareDatetime, BaseModel, Field
from redis.asyncio import Redis
from redis.exceptions import WatchError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import Item as ItemRow
from app.models.item_hash import ItemHash
from app.serializers.feed import Feed, Item
from app.serializers.steam import SteamOffer, SteamPrice, SteamWishlistObservation
from app.services.hash import HashService
from app.services.steam import SteamWishlist

from ._base import BaseRepository

_SIGNIFICANT_CHANGE = 10
_STATE_TTL_SECONDS = 90 * 24 * 60 * 60
_INSERT_BATCH_SIZE = 250


class _GameState(BaseModel):
    offer: SteamOffer | None = None
    last_alert: SteamPrice | None = None


class _WishlistState(BaseModel):
    country: str
    observed_at: AwareDatetime
    games: dict[int, _GameState]
    pending: list[Item] = Field(default_factory=list)


class SteamWishlistRepository(BaseRepository):
    def __init__(
        self, session_factory: Callable[[], AsyncSession], redis: Redis
    ) -> None:
        super().__init__(session_factory)
        self._redis = redis

    async def record(self, feed: Feed, observation: SteamWishlistObservation) -> int:
        wishlist = SteamWishlist.from_url(feed.url)
        if observation.country != wishlist.country:
            raise ValueError("Steam result country does not match the feed")

        key = f"steam:wishlist:state:v1:{feed.id}"
        saved = 0
        while True:
            async with self._redis.pipeline() as pipe:
                await pipe.watch(key)
                raw = await pipe.get(key)
                previous = (
                    _WishlistState.model_validate_json(raw) if raw is not None else None
                )
                if previous is not None:
                    # A retry must deliver earlier events before replacing the checkpoint.
                    saved += await self._insert_events(feed.id, previous.pending)
                    if previous.observed_at >= observation.observed_at:
                        return saved

                state = _next_state(previous, wishlist, observation)
                pipe.multi()
                pipe.set(key, state.model_dump_json(), ex=_STATE_TTL_SECONDS)
                try:
                    await pipe.execute()
                except WatchError:
                    continue
                break

        return saved + await self._insert_events(feed.id, state.pending)

    async def _insert_events(self, feed_id: int, items: list[Item]) -> int:
        if not items:
            return 0
        by_hash = {
            HashService.hash_str(
                f"steam:wishlist:{item.date.isoformat()}:{item.link}"
            ): item
            for item in items
        }
        saved = 0
        async with self._session_factory() as session, session.begin():
            for batch in batched(by_hash, _INSERT_BATCH_SIZE):
                statement = (
                    insert(ItemHash)
                    .values([{"feed_id": feed_id, "hash": key} for key in batch])
                    .on_conflict_do_nothing(
                        index_elements=[ItemHash.feed_id, ItemHash.hash]
                    )
                    .returning(ItemHash.hash)
                )
                new_hashes = (await session.scalars(statement)).all()
                session.add_all(
                    ItemRow(
                        feed_id=feed_id,
                        title=item.title,
                        text=item.text,
                        date=item.date,
                        link=item.link,
                    )
                    for item in (by_hash[key] for key in new_hashes)
                )
                saved += len(new_hashes)
        return saved


def _next_state(
    previous: _WishlistState | None,
    wishlist: SteamWishlist,
    observation: SteamWishlistObservation,
) -> _WishlistState:
    first_poll = previous is None or previous.country != observation.country
    previous_games = previous.games if previous and not first_poll else {}
    games, alerts = _update_games(previous_games, observation.offers)
    return _WishlistState(
        country=observation.country,
        observed_at=observation.observed_at,
        games=games,
        pending=_discount_items(wishlist, observation.observed_at, alerts, first_poll),
    )


def _update_games(
    previous: dict[int, _GameState], offers: dict[int, SteamOffer | None]
) -> tuple[dict[int, _GameState], dict[int, SteamOffer]]:
    games = {}
    alerts = {}
    for app_id, offer in offers.items():
        last_alert = previous[app_id].last_alert if app_id in previous else None
        if offer is None:
            games[app_id] = _GameState(last_alert=last_alert)
            continue
        price = offer.price
        if not price.discount_percent:
            games[app_id] = _GameState(offer=offer)
            continue
        if last_alert is not None and price.currency != last_alert.currency:
            games[app_id] = _GameState(offer=offer, last_alert=price)
            continue
        if last_alert is None or _improved(price, last_alert):
            alerts[app_id] = offer
            last_alert = price
        games[app_id] = _GameState(offer=offer, last_alert=last_alert)
    return games, alerts


def _improved(price: SteamPrice, last_alert: SteamPrice) -> bool:
    return (
        price.final < last_alert.final
        and price.discount_percent - last_alert.discount_percent >= _SIGNIFICANT_CHANGE
    )


def _discount_items(
    wishlist: SteamWishlist,
    date: datetime,
    alerts: dict[int, SteamOffer],
    first_poll: bool,
) -> list[Item]:
    if not alerts:
        return []
    if first_poll:
        rows = [
            f'<li><a href="{_app_url(app_id)}">{escape(_name(app_id, offer))}</a> '
            f"{_price_line(offer.price)}</li>"
            for app_id, offer in alerts.items()
        ]
        return [
            Item(
                date=date,
                link=wishlist.url,
                title=f"Steam wishlist discounts · {wishlist.country} · {len(alerts)}",
                text=f"<ul>{''.join(rows)}</ul>",
            )
        ]
    return [
        Item(
            date=date,
            link=_app_url(app_id),
            title=f"{_name(app_id, offer)} · Steam −{offer.price.discount_percent}%",
            text=f"<p>{_price_line(offer.price)} · {wishlist.country}</p>",
        )
        for app_id, offer in alerts.items()
    ]


def _price_line(price: SteamPrice) -> str:
    current = escape(price.final_formatted)
    initial = escape(price.initial_formatted)
    return f"{current} ({price.currency}), was {initial} · −{price.discount_percent}%"


def _app_url(app_id: int) -> str:
    return f"https://store.steampowered.com/app/{app_id}/"


def _name(app_id: int, offer: SteamOffer) -> str:
    return offer.name or f"Steam app {app_id}"
