import pytest

from app.parsers.dzen import DzenFeed

from . import fetch_items  # noqa

DZEN_FEED_DATA = [
    {"type": "dzen", "parser": DzenFeed, "url": url}
    for url in (
        "https://dzen.ru/jony_me",
        "https://dzen.ru/tatyanareva",
        "https://dzen.ru/id/606fd806cc13cb3c58c05cf5",
        "https://zen.yandex.ru/id/62821ad11b28a94248399434?from=channel",
    )
]


@pytest.mark.parametrize("fetch_items", DZEN_FEED_DATA, indirect=True)
async def test_dzen_feed(fetch_items):  # noqa: F811
    assert fetch_items
    dates = [item.date for item in fetch_items]
    assert dates == sorted(dates, reverse=True)
    for item in fetch_items:
        assert item.text
        assert item.date.tzinfo is not None
        assert item.link.startswith(
            ("https://dzen.ru/video/watch/", "https://dzen.ru/shorts/")
        )
