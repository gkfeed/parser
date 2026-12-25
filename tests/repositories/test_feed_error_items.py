from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.dispatcher import Dispatcher
from app.core.parser_id import ParserId
from app.models import Base
from app.serializers.feed import Feed, FeedFailure, FeedResult
from app.services.broker import BrokerService
from app.services.repositories.feed import FeedRepository
from app.services.repositories.feed_parser import FeedParserRepository
from app.services.repositories.item import ItemsRepository

pytestmark = pytest.mark.integration
EMPTY = {"status": "completed", "result": FeedResult(items=[]).model_dump_json()}
FAILED = {"status": "failed", "result": "failed"}


def unavailable(reason, retry_at=None):
    return {
        "status": "failed",
        "result": FeedFailure(
            error_type="feed_unavailable", reason=reason, retry_at=retry_at
        ).model_dump_json(),
    }


class PollScenario:
    def __init__(self, sessions, feed):
        self.sessions = sessions
        self.feed = feed
        self.broker_url = ""
        self.response = EMPTY
        self.task_ids = count(1)
        self.schedules = FeedParserRepository(sessions)
        self.items = ItemsRepository(sessions)

    def start_dispatcher(self):
        self.dispatcher = Dispatcher(
            broker=BrokerService(self.broker_url),
            feed_repository=FeedRepository(self.sessions),
            feed_parser_repository=self.schedules,
            items_repository=self.items,
            broker_wait_timeout=0,
        )

    async def enqueue(self, request):
        return web.json_response({"task_id": str(next(self.task_ids))})

    async def result(self, request):
        if isinstance(self.response, int):
            return web.Response(status=self.response)
        return web.json_response(self.response)

    async def poll(self, *responses):
        for self.response in responses:
            overdue = datetime.now(UTC) - timedelta(days=1)
            await self.schedules.upsert(self.feed.id, overdue)
            await self.dispatcher.dispatch()
        return await self.items.get_all(self.feed)


@pytest.fixture
async def scenario(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'feed.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    feed = await FeedRepository(sessions).create(
        Feed(id=0, title="News", url="https://example.test/", type=ParserId.WEB)
    )
    scenario = PollScenario(sessions, feed)
    app = web.Application()
    app.router.add_post("/enqueue", scenario.enqueue)
    app.router.add_get("/result/{task}", scenario.result)
    try:
        async with TestServer(app) as server:
            scenario.broker_url = str(server.make_url("/"))
            scenario.start_dispatcher()
            yield scenario
    finally:
        await engine.dispose()


async def test_third_failure_in_a_row_adds_one_error_item(scenario):
    assert await scenario.poll(FAILED, FAILED, EMPTY, FAILED, FAILED) == []

    retry_at = datetime.now(UTC) + timedelta(days=2)
    (item,) = await scenario.poll(unavailable("http_status_429", retry_at))
    assert item.title == "⚠️ News is not updating"
    assert item.text == "The source is limiting requests."
    assert item.link == "https://example.test/#feed-error"

    assert len(await scenario.poll(FAILED)) == 1
    scenario.start_dispatcher()
    assert len(await scenario.poll(FAILED, FAILED, FAILED)) == 1


async def test_broker_errors_do_not_count_and_unknown_reasons_are_hidden(scenario):
    broker_errors = (
        {"status": "failed", "result": "invalid_feed"},
        {"status": "completed", "result": "invalid result JSON"},
        {"status": "pending"},
        503,
    )
    assert await scenario.poll(FAILED, FAILED, *broker_errors) == []

    (item,) = await scenario.poll(unavailable("https://user:pass@example.test/"))
    assert item.text == "The parser could not read the source."
