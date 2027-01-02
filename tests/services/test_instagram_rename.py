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
from app.serializers.feed import Feed, FeedResult
from app.services.broker import BrokerService
from app.services.cache.storage.memory import MemoryStorage
from app.services.cache.temporary import TemporaryCacheService
from app.services.instagram import InstagramAnchor, InstagramMedia, InstagramService
from app.services.repositories.feed import FeedRepository
from app.services.repositories.feed_parser import FeedParserRepository
from app.services.repositories.item import ItemsRepository
from tests.services.test_instagram_responses import CRAWLER, IMAGE, POST
from tests.services.test_instagram_responses import (
    instagram_server as _instagram_server,
)

instagram_server = _instagram_server
pytestmark = pytest.mark.integration
OWNER = "77"
MARKER = f"instagram-post:{OWNER}:Ab_1"


def page(*objects):
    return f'<script type="application/json">{json.dumps(objects)}</script>'


def profile_page(pk, **fields):
    user = {"username": "example", "id": "123", "pk": pk, "is_private": False}
    timeline = {"edges": [{"node": POST}]}
    return page(
        {**user, **fields}, {"id": "123", "polaris_timeline_connection": timeline}
    )


def post_page(shortcode, pk, username):
    user = {"id": "999", "pk": pk, "username": username}
    return page({"code": shortcode, "user": user})


def parser(*markers):
    url = "https://www.instagram.com/example"
    feed = Feed(id=1, title="x", url=url, type=ParserId.INST, markers=list(markers))
    return InstagramFeed(feed)


async def test_profile_posts_become_anchors(instagram_server):
    instagram_server.respond(CRAWLER, profile_page(OWNER))
    anchor = InstagramAnchor(OWNER, "Ab_1")
    cache = TemporaryCacheService[bytes](MemoryStorage())
    service = InstagramService("example", cache, [anchor])

    (media,) = await service.get_media()

    assert isinstance(media, InstagramMedia)
    assert media.url == IMAGE
    assert service.anchors == [anchor]
    assert InstagramAnchor.from_marker(MARKER) == anchor


@pytest.mark.parametrize(
    "crawler",
    [None, profile_page("88"), profile_page("88", is_private=True)],
    ids=["missing", "reassigned", "reassigned_private"],
)
async def test_renamed_profile_becomes_one_item(instagram_server, crawler):
    if crawler is not None:
        instagram_server.respond(CRAWLER, crawler)
    instagram_server.respond("/p/Joint/", post_page("Joint", "55", "co.author"))
    instagram_server.respond("/p/Ab_1/", post_page("Ab_1", OWNER, "new.name"))
    feed = parser(
        f"instagram-post:{OWNER}:Joint", f"instagram-post:{OWNER}:Gone", MARKER
    )

    (item,) = await feed.items

    assert item.title == "🔁 example is now new.name"
    assert item.link == "https://www.instagram.com/new.name#feed-renamed"
    assert item.hash
    assert feed.markers == []
    assert feed.retry_at > datetime.now(UTC) + timedelta(hours=23)


@pytest.mark.parametrize(
    ("crawler", "post", "reason"),
    [
        (None, post_page("Ab_1", OWNER, "example"), "profile_unavailable"),
        (None, post_page("Ab_1", "55", "co.author"), "profile_unavailable"),
        (None, post_page("Ab_1", OWNER, 'bad"name'), "profile_unavailable"),
        (profile_page("88"), "<html></html>", "username_reassigned"),
    ],
    ids=["same_name", "co_author", "invalid_name", "reassigned_owner_unknown"],
)
async def test_unproven_rename_stays_an_error(instagram_server, crawler, post, reason):
    if crawler is not None:
        instagram_server.respond(CRAWLER, crawler)
    instagram_server.respond("/p/Ab_1/", post)

    with pytest.raises(FeedUnavailable) as raised:
        await parser(MARKER).items

    assert raised.value.reason == reason


async def test_markers_survive_between_polls(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'feed.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    feeds, schedules = FeedRepository(sessions), FeedParserRepository(sessions)
    template = parser().feed
    feed, other = await feeds.create(template), await feeds.create(template)
    received = {feed.id: [], other.id: []}
    responses = [["m3", "m2"], ["m4", "m3"], []]

    async def enqueue(request):
        task = Feed.model_validate_json((await request.json())["data"][0])
        received[task.id].append(task.markers)
        return web.json_response({"task_id": f"{task.id}-{len(received[task.id])}"})

    async def result(request):
        feed_id, poll = map(int, request.match_info["task"].split("-"))
        names = responses[poll - 1] if feed_id == feed.id else []
        markers = [f"instagram-post:{OWNER}:{name}" for name in names]
        payload = FeedResult(items=[], markers=markers).model_dump_json()
        return web.json_response({"status": "completed", "result": payload})

    app = web.Application()
    app.router.add_post("/enqueue", enqueue)
    app.router.add_get("/result/{task}", result)
    try:
        async with TestServer(app) as server:
            dispatcher = Dispatcher(
                broker=BrokerService(str(server.make_url("/"))),
                feed_repository=feeds,
                feed_parser_repository=schedules,
                items_repository=ItemsRepository(sessions),
            )
            for _ in responses:
                for polled in (feed, other):
                    overdue = datetime.now(UTC) - timedelta(days=1)
                    await schedules.upsert(polled.id, overdue)
                await dispatcher.dispatch()
    finally:
        await engine.dispose()

    polls = [
        [marker.rsplit(":", 1)[-1] for marker in poll] for poll in received[feed.id]
    ]
    assert polls == [[], ["m3", "m2"], ["m4", "m3", "m2"]]
    assert received[other.id] == [[], [], []]
