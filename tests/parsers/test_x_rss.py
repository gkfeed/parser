import re

import pytest

from app.parsers.x import XFeed

from . import fetch_items  # noqa: F401


@pytest.mark.parametrize(
    "fetch_items",
    [{"type": "x", "parser": XFeed, "url": "https://x.com/theo"}],
    indirect=True,
)
async def test_x_profile(fetch_items):  # noqa: F811
    assert 0 < len(fetch_items) <= 30
    dates = [item.date for item in fetch_items]
    assert dates == sorted(dates, reverse=True)
    for item in fetch_items:
        assert re.fullmatch(r"https://x\.com/theo/status/[0-9]+", item.link)
        assert item.text.strip()
