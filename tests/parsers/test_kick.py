import json
from urllib.request import Request, urlopen

import pytest

from app.parsers.kick import KickFeed
from app.services.http import HttpService

from . import fetch_items  # noqa: F401

LIVE_CHANNELS_URL = "https://kick.com/stream/livestreams/en?page=1&limit=1&sort=desc"


def live_kick_feed() -> dict:
    request = Request(LIVE_CHANNELS_URL, headers=HttpService.headers)
    with urlopen(request, timeout=30) as response:
        channel = json.load(response)["data"][0]["channel"]["slug"]
    return {
        "type": "kick",
        "parser": KickFeed,
        "url": f"https://kick.com/{channel}",
    }


@pytest.mark.parametrize("fetch_items", [live_kick_feed], indirect=True)
async def test_kick_feed(fetch_items):  # noqa: F811
    assert len(fetch_items) == 1
    item = fetch_items[0]
    assert item.link.startswith("https://kick.com/")
    channel = item.link.rsplit("/", 1)[-1]
    assert item.title.startswith(f"{channel}: ")
    assert item.date.tzinfo is not None
    assert '<img src="https://' in item.text
