from datetime import UTC, datetime
from html import escape

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.models.item import Item
from app.models.steam_wishlist import SteamWishlistState
from app.serializers.feed import Feed
from app.serializers.steam import SteamOffer, SteamPrice, SteamWishlistObservation
from app.services.steam import SteamWishlist

from ._base import BaseRepository

_SIGNIFICANT_CHANGE = 10


class _GameState(BaseModel):
    offer: SteamOffer | None = None
    last_alert: SteamPrice | None = None


class _WishlistState(BaseModel):
    country: str
    games: dict[int, _GameState]


class SteamWishlistRepository(BaseRepository):
    async def record(self, feed: Feed, observation: SteamWishlistObservation) -> int:
        wishlist = SteamWishlist.from_url(feed.url)
        if observation.country != wishlist.country:
            raise ValueError("Steam result country does not match the feed")

        async with self._session_factory() as session, session.begin():
            await session.execute(
                insert(SteamWishlistState)
                .values(feed_id=feed.id, games={})
                .on_conflict_do_nothing(index_elements=[SteamWishlistState.feed_id])
            )
            state = (
                await session.scalars(
                    select(SteamWishlistState)
                    .where(SteamWishlistState.feed_id == feed.id)
                    .with_for_update()
                )
            ).one()
            if (
                state.observed_at is not None
                and _utc(state.observed_at) >= observation.observed_at
            ):
                return 0

            previous = (
                _WishlistState.model_validate(state.games)
                if state.observed_at
                else None
            )
            first_poll = previous is None or previous.country != observation.country
            previous_games = previous.games if previous and not first_poll else {}
            games, alerts = _update_games(previous_games, observation.offers)
            items = _discount_items(
                feed.id, wishlist, observation.observed_at, alerts, first_poll
            )

            state.games = _WishlistState(
                country=observation.country, games=games
            ).model_dump(mode="json")
            state.observed_at = observation.observed_at
            # The locked snapshot is the event boundary. Identical offers in
            # separate sales intentionally produce separate item rows.
            session.add_all(items)
            return len(items)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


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
    feed_id: int,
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
                feed_id=feed_id,
                date=date,
                link=wishlist.url,
                title=f"Steam wishlist discounts · {wishlist.country} · {len(alerts)}",
                text=f"<ul>{''.join(rows)}</ul>",
            )
        ]
    return [
        Item(
            feed_id=feed_id,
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
