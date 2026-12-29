import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.services.broker import BrokerService

pytestmark = pytest.mark.integration


@pytest.fixture
async def broker_server():
    """The worker claims the task just before the wait deadline."""
    statuses = iter(["queued", "running", "completed"])
    cancelled = []

    async def enqueue(request):
        return web.json_response({"task_id": "1"})

    async def result(request):
        return web.json_response({"status": next(statuses), "result": "items"})

    async def cancel(request):
        cancelled.append(request.match_info["task_id"])
        return web.json_response({})

    app = web.Application()
    app.router.add_post("/enqueue", enqueue)
    app.router.add_get("/result/{task_id}", result)
    app.router.add_delete("/cancel/{task_id}", cancel)
    async with TestServer(app) as server:
        yield BrokerService(str(server.make_url("/"))), cancelled


async def test_time_in_queue_does_not_shorten_processing(broker_server):
    broker, cancelled = broker_server
    # The second poll sees the claimed task after the one-second timeout.
    assert await broker.put_and_wait_for_result("parse", [], timeout=1) == "items"
    assert cancelled == []
