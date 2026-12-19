import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.parser_id import ParserId
from app.models import Base
from app.serializers.feed import Feed, Item
from app.services.hash import HashService
from app.services.repositories.feed import FeedRepository
from app.services.repositories.item import ItemsRepository
from app.utils.db_url import build_postgres_asyncpg_url

pytestmark = pytest.mark.integration
FIRST_POLL = datetime(2026, 1, 1, tzinfo=UTC)
NEXT_POLL = FIRST_POLL + timedelta(hours=3)


@pytest.fixture
async def postgres_engine():
    url = os.environ.get("PARSER_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set PARSER_TEST_POSTGRES_URL to run the PostgreSQL tests")

    schema = f"parser_test_{uuid4().hex}"
    engine = create_async_engine(
        build_postgres_asyncpg_url(url),
        connect_args={"server_settings": {"search_path": schema}},
    )
    try:
        async with engine.begin() as connection:
            await connection.execute(CreateSchema(schema))
            await connection.run_sync(Base.metadata.create_all)
        yield engine
    finally:
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    DropSchema(schema, cascade=True, if_exists=True)
                )
        finally:
            await engine.dispose()


@pytest.fixture
async def youtube_search_feed(postgres_engine):
    session_factory = async_sessionmaker(postgres_engine, expire_on_commit=False)
    feed = await FeedRepository(session_factory).create(
        Feed(
            id=0,
            title="Factorio",
            url="https://www.youtube.com/results?search_query=Factorio",
            type=ParserId.YT,
        )
    )
    return feed, ItemsRepository(session_factory)


def video(video_id: str, date: datetime, text: str) -> Item:
    link = f"https://www.youtube.com/watch?v={video_id}"
    return Item(
        title="YT: Channel",
        text=text,
        date=date,
        link=link,
        hash=HashService.hash_str(link),
    )


@pytest.mark.parametrize("initially_empty", [True, False], ids=["empty", "nonempty"])
async def test_first_poll_seeds_search_without_publishing(
    youtube_search_feed, initially_empty
):
    feed, repository = youtube_search_feed
    existing = video("aaaaaaaaaaa", FIRST_POLL - timedelta(hours=1), "Existing video")
    initial_results = [] if initially_empty else [existing]
    saved = await repository.add_items_to_feed(
        feed, initial_results, youtube_search_started_at=FIRST_POLL
    )
    assert saved == await repository.get_all(feed) == []

    discovered_late = video(
        "bbbbbbbbbbb", FIRST_POLL - timedelta(minutes=5), "Discovered late"
    )
    date_after_first_poll = FIRST_POLL + timedelta(minutes=5)
    fresh = video("ccccccccccc", date_after_first_poll, "New video")
    next_results = [discovered_late, fresh]
    if not initially_empty:
        # A changed publication date cannot make a seeded ID new again.
        next_results.append(existing.model_copy(update={"date": date_after_first_poll}))
    saved = await repository.add_items_to_feed(
        feed, next_results, youtube_search_started_at=NEXT_POLL
    )
    assert saved == [fresh]
    assert [item.link for item in await repository.get_all(feed)] == [fresh.link]


async def test_concurrent_polls_store_a_video_once(
    postgres_engine, youtube_search_feed
):
    feed, repository = youtube_search_feed
    await repository.add_items_to_feed(feed, [], youtube_search_started_at=FIRST_POLL)
    fresh = video("ccccccccccc", FIRST_POLL + timedelta(minutes=5), "New video")
    renamed = fresh.model_copy(update={"text": "Updated title"})

    # Give both polls a ready connection before starting either save.
    async with postgres_engine.connect(), postgres_engine.connect():
        pass
    first, second = await asyncio.gather(
        repository.add_items_to_feed(
            feed, [fresh], youtube_search_started_at=NEXT_POLL
        ),
        repository.add_items_to_feed(
            feed, [renamed], youtube_search_started_at=NEXT_POLL
        ),
    )

    assert [item.link for item in first + second] == [fresh.link]
    assert [item.link for item in await repository.get_all(feed)] == [fresh.link]


async def test_failed_commit_rolls_back_items_and_seen_ids(
    postgres_engine, youtube_search_feed
):
    feed, repository = youtube_search_feed
    await repository.add_items_to_feed(feed, [], youtube_search_started_at=FIRST_POLL)
    # Fail at commit after PostgreSQL has accepted the item and hash inserts.
    async with postgres_engine.begin() as connection:
        await connection.exec_driver_sql(
            "ALTER TABLE item ADD CONSTRAINT test_unique_text UNIQUE (text) "
            "DEFERRABLE INITIALLY DEFERRED"
        )
    date_after_first_poll = FIRST_POLL + timedelta(minutes=5)
    first = video("ccccccccccc", date_after_first_poll, "Same text")
    second = video("ddddddddddd", date_after_first_poll, "Same text")

    with pytest.raises(IntegrityError, match="test_unique_text"):
        await repository.add_items_to_feed(
            feed, [first, second], youtube_search_started_at=NEXT_POLL
        )
    assert await repository.get_all(feed) == []

    second.text = "Corrected text"
    saved = await repository.add_items_to_feed(
        feed, [first, second], youtube_search_started_at=NEXT_POLL
    )
    assert saved == [first, second]
    assert {item.link for item in await repository.get_all(feed)} == {
        first.link,
        second.link,
    }
