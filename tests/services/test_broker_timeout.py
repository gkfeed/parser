import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.services.broker import BrokerError, BrokerNoWorker, BrokerService

pytestmark = pytest.mark.integration


@pytest.fixture
async def broker_server(status):
    tasks = {}
    cancelled = []

    async def enqueue(request):
        task_id = str(len(tasks) + 1)
        tasks[task_id] = status if task_id == "1" else "completed"
        return web.json_response({"task_id": task_id})

    async def result(request):
        task_id = request.match_info["task_id"]
        return web.json_response({"status": tasks[task_id], "result": task_id})

    async def cancel(request):
        cancelled.append(request.match_info["task_id"])
        return web.json_response({})

    app = web.Application()
    app.router.add_post("/enqueue", enqueue)
    app.router.add_get("/result/{task_id}", result)
    app.router.add_delete("/cancel/{task_id}", cancel)
    async with TestServer(app) as server:
        yield BrokerService(str(server.make_url("/"))), tasks, cancelled


@pytest.mark.parametrize("status", ["queued", "pending"])
async def test_unclaimed_timeout_reuses_task(broker_server):
    broker, tasks, cancelled = broker_server
    with pytest.raises(BrokerNoWorker) as exc:
        await broker.put_and_wait_for_result("parse", [], timeout=0, task_key="feed:1")
    assert exc.value.task_id == "1"
    tasks["1"] = "completed"
    assert (
        await broker.put_and_wait_for_result("parse", [], timeout=0, task_key="feed:1")
        == "1"
    )
    assert len(tasks) == 1
    assert cancelled == []


@pytest.mark.parametrize("status", ["running", "processing"])
async def test_claimed_timeout_cancels_task(broker_server):
    broker, _, cancelled = broker_server
    with pytest.raises(BrokerError, match="Timeout"):
        await broker.put_and_wait_for_result("parse", [], timeout=0, task_key="feed:1")
    assert cancelled == ["1"]
    assert (
        await broker.put_and_wait_for_result("parse", [], timeout=0, task_key="feed:1")
        == "2"
    )
