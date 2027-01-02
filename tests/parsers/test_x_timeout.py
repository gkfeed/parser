import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.extensions.parsers.exceptions import FeedUnavailable
from app.parsers.x import XFeed
from app.serializers.feed import Feed

pytestmark = pytest.mark.integration


@pytest.fixture
async def silent_rsshub():
    """Accept the request and never answer it."""
    stopped = asyncio.Event()

    async def profile(request):
        await stopped.wait()
        return web.Response()

    app = web.Application()
    app.router.add_get("/twitter/user/theo", profile)
    async with TestServer(app) as server:
        yield str(server.make_url("/twitter/user/theo"))
        stopped.set()


async def test_silent_source_does_not_hold_the_worker(silent_rsshub):
    class SilentXFeed(XFeed):
        feed_url = silent_rsshub
        request_timeout = 0.2

    feed = Feed(id=1, title="theo", url="https://x.com/theo", type="x")
    async with asyncio.timeout(5):
        with pytest.raises(FeedUnavailable) as error:
            await SilentXFeed(feed).items
    assert error.value.reason == "http_request_failed"
