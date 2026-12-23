import asyncio
from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.dispatcher import Dispatcher
from app.core.parser_id import ParserId
from app.models import Base
from app.serializers.feed import Feed, FeedFailure, FeedResult, Item
from app.services.broker import BrokerService
from app.services.repositories.feed import FeedRepository
from app.services.repositories.feed_parser import FeedParserRepository
from app.services.repositories.feed_poll import FeedPollRepository
from app.services.repositories.item import ItemsRepository

pytestmark = pytest.mark.integration
EMPTY = {"status": "completed", "result": FeedResult(items=[]).model_dump_json()}
FAILED = {"status": "failed", "result": "failed"}


class PollScenario:
    def __init__(self, session_factory, broker_url, feed):
        self.sessions = session_factory
        self.broker_url = broker_url
        self.feed = feed
        self.responses = {}
        self.calls = []
        self.enqueued = count(1)
        self.response = EMPTY
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.schedules = FeedParserRepository(session_factory)
        self.items = ItemsRepository(session_factory)

    def dispatcher(self):
        return Dispatcher(
            broker=BrokerService(self.broker_url),
            feed_repository=FeedRepository(self.sessions),
            feed_parser_repository=self.schedules,
            items_repository=self.items,
            feed_poll_repository=FeedPollRepository(self.sessions),
            broker_wait_timeout=0,
        )

    async def enqueue(self, request):
        task_id = str(next(self.enqueued))
        self.responses[task_id] = self.response
        return web.json_response({"task_id": task_id})

    async def result(self, request):
        task_id = request.match_info["task"]
        self.calls.append(task_id)
        self.waiting.set()
        await self.release.wait()
        response = self.responses[task_id]
        if isinstance(response, int):
            return web.Response(status=response)
        return web.json_response(response)

    async def run(self, response=EMPTY):
        self.response = response
        await self.schedules.upsert(self.feed.id, datetime.now(UTC) - timedelta(days=1))
        await self.dispatcher().dispatch()

    async def events(self):
        async with self.sessions() as session:
            result = await session.execute(
                text("SELECT * FROM feed_poll_event ORDER BY id")
            )
            return result.mappings().all()

    async def execute(self, statement):
        async with self.sessions() as session, session.begin():
            await session.execute(text(statement))


@pytest.fixture
async def scenario(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'poll.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    feed = await FeedRepository(sessions).create(
        Feed(
            id=0,
            title="Weekly news",
            url="https://example.test/?token=secret",
            type=ParserId.WEB,
        )
    )
    app = web.Application()
    server = TestServer(app)
    poll = PollScenario(sessions, "", feed)
    app.router.add_post("/enqueue", poll.enqueue)
    app.router.add_get("/result/{task}", poll.result)
    try:
        async with server:
            poll.broker_url = str(server.make_url("/"))
            yield poll
    finally:
        await engine.dispose()


def unavailable(reason, retry_at=None):
    return {
        "status": "failed",
        "result": FeedFailure(
            error_type="feed_unavailable", reason=reason, retry_at=retry_at
        ).model_dump_json(),
    }


async def test_failure_and_recovery_events_survive_dispatcher_restarts(scenario):
    await scenario.run(FAILED)
    await scenario.run(FAILED)
    before = datetime.now(UTC)
    await scenario.run()
    after = datetime.now(UTC)

    await scenario.run(FAILED)
    await scenario.run(FAILED)
    assert await scenario.events() == []

    retry_at = datetime.now(UTC) + timedelta(days=2)
    await scenario.run(unavailable("http_status_429", retry_at=retry_at))
    schedule = await scenario.schedules.get_by_feed_id(scenario.feed.id)
    assert schedule.next_run_at.replace(tzinfo=UTC) == retry_at

    await scenario.run(FAILED)
    (failure,) = await scenario.events()
    assert failure["kind"] == "failed"
    assert failure["feed_id"] == scenario.feed.id
    assert failure["feed_title"] == "Weekly news"
    assert failure["reason"] == "The source is limiting requests."
    last_success = datetime.fromisoformat(failure["last_success_at"]).replace(
        tzinfo=UTC
    )
    assert before <= last_success <= after

    await scenario.run()
    await scenario.run()
    assert [event["kind"] for event in await scenario.events()] == [
        "failed",
        "recovered",
    ]

    for _ in range(3):
        await scenario.run(FAILED)
    events = await scenario.events()
    assert [event["kind"] for event in events] == ["failed", "recovered", "failed"]
    assert events[2]["last_success_at"] > failure["last_success_at"]
    assert len({event["id"] for event in events}) == 3
    assert await scenario.items.get_all(scenario.feed) == []


async def test_broker_errors_do_not_count_and_unknown_reasons_are_safe(scenario):
    await scenario.run(FAILED)
    await scenario.run(FAILED)
    for response in (
        {"status": "failed", "result": "invalid_feed"},
        {"status": "failed", "result": "result_submission_failed"},
        {"status": "completed", "result": "invalid result JSON"},
        {"status": "pending"},
        503,
    ):
        await scenario.run(response)
    assert await scenario.events() == []

    await scenario.run(
        unavailable("http_status_429 https://user:pass@example.test/?token=secret")
    )
    (failure,) = await scenario.events()
    assert failure["kind"] == "failed"
    assert failure["last_success_at"] is None
    assert failure["reason"] == "The parser could not read the source."


async def test_overlapping_polls_count_one_failure(scenario):
    scenario.response = FAILED
    scenario.release.clear()
    async with asyncio.TaskGroup() as group:
        for _ in range(2):
            scenario.waiting.clear()
            group.create_task(scenario.dispatcher().dispatch())
            await asyncio.wait_for(scenario.waiting.wait(), 5)
        scenario.release.set()
    assert scenario.calls == ["1", "2"]

    await scenario.run(FAILED)
    assert await scenario.events() == []
    await scenario.run(FAILED)
    assert [event["kind"] for event in await scenario.events()] == ["failed"]


async def test_recovery_is_recorded_once_after_rejected_event_write(scenario):
    for _ in range(3):
        await scenario.run(FAILED)
    item = Item(
        title="New article",
        text="Body",
        date=datetime.now(UTC),
        link="https://example.test/item",
    )
    response = {
        "status": "completed",
        "result": FeedResult(items=[item]).model_dump_json(),
    }
    await scenario.execute(
        "CREATE TRIGGER reject_event BEFORE INSERT ON feed_poll_event "
        "BEGIN SELECT RAISE(ABORT, 'event write rejected'); END"
    )
    with pytest.RaisesGroup(IntegrityError):
        await scenario.run(response)
    assert [event["kind"] for event in await scenario.events()] == ["failed"]

    await scenario.execute("DROP TRIGGER reject_event")
    scenario.response = response
    await scenario.dispatcher().dispatch()
    await scenario.run(response)
    assert [event["kind"] for event in await scenario.events()] == [
        "failed",
        "recovered",
    ]
    assert [item.title for item in await scenario.items.get_all(scenario.feed)] == [
        "New article"
    ]
