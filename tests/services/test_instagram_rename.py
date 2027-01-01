"""Renamed profiles through local Instagram, broker and database boundaries."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.dispatcher import Dispatcher
from app.core.parser_id import ParserId
from app.extensions.parsers.exceptions import FeedUnavailable
from app.models import Base
from app.parsers.instagram import InstagramFeed
from app.serializers.feed import Feed, FeedContext, FeedResult, Item
from app.serializers.feed_error import build_feed_error_item
from app.serializers.feed_renamed import build_feed_renamed_item
from app.services.broker import BrokerService
from app.services.cache.storage.memory import MemoryStorage
from app.services.cache.temporary import TemporaryCacheService
from app.services.instagram import InstagramMedia, InstagramService
from app.services.repositories.feed import FeedRepository
from app.services.repositories.feed_parser import FeedParserRepository
from app.services.repositories.item import ItemsRepository
from tests.services.test_instagram_responses import (
    API,
    CRAWLER,
    IMAGE,
    POST,
    api_profile,
    crawler_page,
)
from tests.services.test_instagram_responses import (
    instagram_server as _instagram_server,
)

instagram_server = _instagram_server
pytestmark = pytest.mark.integration
URL = "https://www.instagram.com/example"


def post_page(shortcode, username):
    post = {"code": shortcode, "user": {"pk": "77", "username": username}}
    return f'<script type="application/json">{json.dumps(post)}</script>'


def author_posts(local, **owners):
    for shortcode, username in owners.items():
        local.respond(f"/p/{shortcode}/", post_page(shortcode, username))


def service(*known_posts):
    cache = TemporaryCacheService[bytes](MemoryStorage())
    return InstagramService("example", cache, known_posts)


def owner_lookups(local):
    return sum(
        count
        for path, count in local.requests.items()
        if path.startswith("/p/") and "embed" not in path
    )


@pytest.mark.parametrize(
    ("source", "profile"),
    [
        (CRAWLER, None),
        (CRAWLER, crawler_page([POST])),
        (API, api_profile([])),
        (API, api_profile([], is_private=True)),
    ],
    ids=["missing", "reassigned", "reassigned_empty", "reassigned_private"],
)
async def test_renamed_account_becomes_one_item(instagram_server, source, profile):
    if profile is not None:
        instagram_server.respond(source, profile)
    author_posts(instagram_server, Old1="new.name", Joint="co.author", Old2="new.name")
    links = [
        f"https://www.instagram.com/p/{name}/" for name in ("Old1", "Joint", "Old2")
    ]
    context = FeedContext(item_links=[*links, "https://example.com/story"])
    parser = InstagramFeed(
        Feed(id=1, title="x", url=URL, type=ParserId.INST, context=context)
    )
    parser.cache = TemporaryCacheService(MemoryStorage())

    (item,) = await parser.items

    assert item.title == "🔁 example is now new.name"
    assert item.link == "https://www.instagram.com/new.name#feed-renamed"
    assert item.hash
    assert parser.retry_at is not None
    assert parser.retry_at > datetime.now(UTC) + timedelta(hours=23)


@pytest.mark.parametrize(
    "owners",
    [
        {},
        {"Old1": "new.name"},
        {"Old1": "new.name", "Old2": "co.author"},
        {"Old1": "new.name", "Old2": "new.name", "Old3": "Example"},
        {"Old1": 'bad"name', "Old2": 'bad"name'},
    ],
    ids=["unreadable", "one_post", "different_owners", "old_name", "invalid_name"],
)
async def test_unproven_rename_changes_nothing(instagram_server, owners):
    author_posts(instagram_server, **owners)
    instagram = service("Old1", "Old2", "Old3")

    with pytest.raises(FeedUnavailable) as raised:
        await instagram.get_media()
    assert raised.value.reason == "profile_unavailable"

    lookups = owner_lookups(instagram_server)
    assert 0 < lookups <= 3
    instagram_server.respond(CRAWLER, crawler_page([POST]))
    media = InstagramMedia(IMAGE, f"{instagram_server.base_url}/p/Ab_1/")
    assert await instagram.get_media() == [media]
    assert owner_lookups(instagram_server) == lookups


@pytest.mark.parametrize("known_posts", [(), ("Ab_1", "Old1", "Old2")])
async def test_familiar_profile_needs_no_lookups(instagram_server, known_posts):
    instagram_server.respond(CRAWLER, crawler_page([POST]))
    author_posts(instagram_server, Ab_1="new.name", Old1="new.name", Old2="new.name")

    (media,) = await service(*known_posts).get_media()

    assert media.url == IMAGE
    assert owner_lookups(instagram_server) == 0


async def test_only_parsers_that_ask_receive_recent_links(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'feed.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    feeds, items = FeedRepository(sessions), ItemsRepository(sessions)
    received = {}

    def item(text, number):
        link = f"https://www.instagram.com/p/{number}/"
        return Item(title="x", text=text, date=datetime.now(UTC), link=link)

    async def enqueue(request):
        task = Feed.model_validate_json((await request.json())["data"][0])
        received[task.id] = task.context.item_links
        return web.json_response({"task_id": str(task.id)})

    async def result(_request):
        payload = FeedResult(items=[]).model_dump_json()
        return web.json_response({"status": "completed", "result": payload})

    app = web.Application()
    app.router.add_post("/enqueue", enqueue)
    app.router.add_get("/result/{task}", result)
    try:
        asking, new, other = [
            await feeds.create(Feed(id=0, title="x", url=URL, type=feed_type))
            for feed_type in (ParserId.INST, ParserId.INST, ParserId.WEB)
        ]
        posts = [item("first image", number) for number in range(14)]
        notices = [
            build_feed_error_item(asking, "private_profile"),
            build_feed_renamed_item("example", "new", "https://www.instagram.com/new"),
        ]
        # Post 5 gets a second image and becomes the most recent one.
        await items.add_items_to_feed(
            asking, [*posts, item("second image", 5), *notices]
        )
        await items.add_items_to_feed(other, posts)
        async with TestServer(app) as server:
            await Dispatcher(
                broker=BrokerService(str(server.make_url("/"))),
                feed_repository=feeds,
                feed_parser_repository=FeedParserRepository(sessions),
                items_repository=items,
            ).dispatch()
    finally:
        await engine.dispose()

    numbers = [5, 13, 12, 11, 10, 9, 8, 7, 6, 4, 3, 2]
    expected = [f"https://www.instagram.com/p/{number}/" for number in numbers]
    assert received == {asking.id: expected, new.id: [], other.id: []}
