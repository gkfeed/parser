import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.services.broker import BrokerError, BrokerService

pytestmark = pytest.mark.integration


@pytest.fixture
async def broker_server():
    """The first task fails with the statuses set by the test, others complete."""
    enqueued = []
    first_task = {"result": 200, "cancel": 200}

    async def enqueue(request):
        enqueued.append(str(len(enqueued) + 1))
        return web.json_response({"task_id": enqueued[-1]})

    async def result(request):
        task_id = request.match_info["task_id"]
        if task_id != "1":
            return web.json_response({"status": "completed", "result": task_id})
        return web.json_response({"status": "running"}, status=first_task["result"])

    async def cancel(request):
        return web.json_response({}, status=first_task["cancel"])

    app = web.Application()
    app.router.add_post("/enqueue", enqueue)
    app.router.add_get("/result/{task_id}", result)
    app.router.add_delete("/cancel/{task_id}", cancel)
    async with TestServer(app) as server:
        yield BrokerService(str(server.make_url("/"))), first_task, enqueued


@pytest.mark.parametrize("endpoint", ["result", "cancel"])
async def test_missing_task_is_replaced_on_next_call(broker_server, endpoint):
    broker, first_task, enqueued = broker_server
    first_task[endpoint] = 404
    with pytest.raises(BrokerError):
        await broker.put_and_wait_for_result("parse", [], timeout=0, task_key="feed:1")
    assert enqueued == ["1"]
    assert (
        await broker.put_and_wait_for_result("parse", [], timeout=0, task_key="feed:1")
        == "2"
    )


@pytest.mark.parametrize("endpoint", ["result", "cancel"])
async def test_temporary_error_keeps_task(broker_server, endpoint):
    broker, first_task, enqueued = broker_server
    first_task[endpoint] = 502
    for _ in range(2):
        with pytest.raises(BrokerError):
            await broker.put_and_wait_for_result(
                "parse", [], timeout=0, task_key="feed:1"
            )
    assert enqueued == ["1"]
