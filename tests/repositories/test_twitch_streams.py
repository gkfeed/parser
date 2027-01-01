import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from yarl import URL

from app.core.parser_id import ParserId
from app.parsers.twitch import TwitchFeed

CHANNEL_URL = "https://twitch.tv/streamer"
FIRST_START = "2026-12-29T18:00:05Z"
# Same minute as the first broadcast: a quick restart is still a new one.
SECOND_START = "2026-12-29T18:00:50Z"


@pytest.fixture
async def twitch_api(monkeypatch):
    stream = {}

    async def token(_request):
        return web.json_response({"access_token": "token"})

    async def streams(_request):
        return web.json_response({"data": [stream]})

    app = web.Application()
    app.router.add_post("/oauth2/token", token)
    app.router.add_get("/helix/streams", streams)
    original_request = aiohttp.ClientSession.request

    async with TestServer(app) as server:

        def local_request(session, method, url, **kwargs):
            return original_request(
                session, method, server.make_url(URL(url).path_qs), **kwargs
            )

        monkeypatch.setattr(aiohttp.ClientSession, "request", local_request)
        yield stream


@pytest.mark.parametrize(
    ("second_title", "second_start", "stored"),
    [
        pytest.param("Title", SECOND_START, 2, id="new-broadcast-same-title"),
        pytest.param("New title", SECOND_START, 2, id="new-broadcast-new-title"),
        pytest.param("Title", FIRST_START, 1, id="same-broadcast-polled-twice"),
        pytest.param("New title", FIRST_START, 1, id="same-broadcast-new-title"),
    ],
)
async def test_each_broadcast_is_stored_once(
    twitch_api, create_feed, items_repository, second_title, second_start, stored
):
    feed = (await create_feed()).model_copy(
        update={"type": ParserId.TWITCH, "url": CHANNEL_URL}
    )

    for title, started_at in (("Title", FIRST_START), (second_title, second_start)):
        twitch_api.update(title=title, started_at=started_at)
        parser = TwitchFeed(feed)
        items = await parser.apply_hashes(await parser.items)
        await items_repository.add_items_to_feed(feed, items)

    saved = await items_repository.get_all(feed)
    assert len(saved) == stored
    assert saved[0].title == "streamer: Title"
    assert {item.link for item in saved} == {CHANNEL_URL}
