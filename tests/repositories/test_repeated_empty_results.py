from datetime import UTC, datetime, timedelta

import pytest

from app.core.parser_id import ParserId
from app.serializers.feed import Feed, FeedResult, Item
from app.services.repositories.feed import FeedRepository
from tests.repositories.test_feed_error_items import (
    EMPTY,
    FAILED,
    unavailable,
)
from tests.repositories.test_feed_error_items import scenario as _scenario

scenario = _scenario
pytestmark = pytest.mark.integration


def story(name):
    item = Item(
        title=name,
        text=name,
        date=datetime.now(UTC),
        link=f"https://example.test/{name}",
        hash=name,
    )
    return {
        "status": "completed",
        "result": FeedResult(items=[item]).model_dump_json(),
    }


@pytest.fixture
async def stories(scenario):
    scenario.feed = await FeedRepository(scenario.sessions).create(
        Feed(
            id=0,
            title="Stories",
            url="https://example.test/stories",
            type=ParserId.STORIES,
        )
    )
    return scenario


async def test_long_empty_streak_adds_one_error_item(stories):
    assert await stories.poll(*[EMPTY] * 13) == []

    (item,) = await stories.poll(EMPTY)
    assert item.title == "⚠️ Stories is not updating"
    assert "no content many times in a row" in item.text

    assert len(await stories.poll(*[EMPTY] * 20)) == 1


async def test_content_restarts_the_empty_streak(stories):
    assert len(await stories.poll(*[EMPTY] * 13, story("first"), *[EMPTY] * 13)) == 1
    assert len(await stories.poll(EMPTY)) == 2


async def test_a_failure_does_not_restart_the_empty_streak(stories):
    assert await stories.poll(*[EMPTY] * 7, FAILED, *[EMPTY] * 6) == []
    assert len(await stories.poll(EMPTY)) == 1


async def test_normally_empty_feeds_do_not_warn(scenario):
    assert await scenario.poll(*[EMPTY] * 30) == []


async def test_unlisted_reason_code_is_shown(scenario):
    retry_at = datetime.now(UTC) + timedelta(days=2)
    (item,) = await scenario.poll(*[unavailable("http_status_520", retry_at)] * 3)
    assert item.text == "The parser could not read the source (http_status_520)."
