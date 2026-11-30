from datetime import UTC, datetime, timedelta
from socket import AF_INET, SOCK_STREAM, socket

import pytest
from aiohttp import web

from app.core.parsers import FeedParsingContext
from app.extensions.parsers.exceptions import FeedUnavailable
from app.parsers import PARSERS
from app.serializers.feed import Feed
from app.services.epic_games import EpicGamesClient


def offer(title, start, end, *, original=1000, current=0, upcoming=False):
    promotion = {
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "discountSetting": {"discountType": "PERCENTAGE", "discountPercentage": 0},
    }
    return {
        "id": title,
        "namespace": "games",
        "title": title,
        "price": {"totalPrice": {"originalPrice": original, "discountPrice": current}},
        "promotions": {
            "promotionalOffers": []
            if upcoming
            else [{"promotionalOffers": [promotion]}],
            "upcomingPromotionalOffers": [{"promotionalOffers": [promotion]}]
            if upcoming
            else [],
        },
        "offerMappings": [{"pageSlug": title.lower()}],
    }


async def test_epic_feed_http_and_persistence(
    monkeypatch, create_feed, items_repository
):
    now = datetime.now(UTC)
    start, end = now - timedelta(days=1), now + timedelta(days=1)
    active = offer("Game", start, end)
    elements = [
        active,
        active,
        offer(
            "Future", now + timedelta(days=1), end + timedelta(days=2), upcoming=True
        ),
        offer("FreeToPlay", start, end, original=0),
        offer("Paid", start, end, current=100),
        offer("Expired", start - timedelta(days=2), start),
    ]
    status = 200

    async def handler(request):
        return web.json_response(
            {"data": {"Catalog": {"searchStore": {"elements": elements}}}},
            status=status,
        )

    app = web.Application()
    app.router.add_get("/promotions", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    listener = socket(AF_INET, SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    site = web.SockSite(runner, listener)
    await site.start()
    base_url = f"http://127.0.0.1:{port}/promotions"
    stored_feed = await create_feed()
    feed = Feed(
        id=stored_feed.id,
        title="Epic",
        type="epic:freegames",
        url="https://store.epicgames.com/en-US/free-games",
    )
    context = FeedParsingContext()
    for parser_id, parser in PARSERS.items():
        context.register_parser(parser_id, parser)

    async def fetch(version):
        monkeypatch.setattr(EpicGamesClient, "url", f"{base_url}?v={version}")
        return await context.execute_parser(feed, {})

    try:
        first = await fetch(1)
        assert [item.title for item in first] == ["Game"]
        assert first[0].link == "https://store.epicgames.com/en-US/p/game"
        assert end.isoformat() in first[0].text
        assert len(await items_repository.add_items_to_feed(feed, first)) == 1
        assert await items_repository.add_items_to_feed(feed, await fetch(2)) == []

        elements[:] = [
            offer("Game", start + timedelta(hours=1), end + timedelta(hours=1))
        ]
        again = await fetch(3)
        assert len(await items_repository.add_items_to_feed(feed, again)) == 1
        assert len(await items_repository.get_all(feed)) == 2

        elements.clear()
        assert await fetch(4) == []
        elements.append({"title": "broken"})
        with pytest.raises(ValueError):
            await fetch(5)
        status = 503
        with pytest.raises(FeedUnavailable, match="http_request_failed"):
            await fetch(6)
    finally:
        await runner.cleanup()
