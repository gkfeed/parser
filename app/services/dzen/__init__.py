import asyncio
import json
import re
from urllib.parse import urlencode, urlsplit

import requests

from app.extensions.parsers.exceptions import FeedUnavailable
from app.services.http import HttpRequestError, HttpService

_BASE_URL = "https://dzen.ru"
# Anonymous visitors can continue without an SSO round trip.
_HEADERS = {
    **HttpService.headers,
    "Cookie": "zen_sso_checked=1; zen_vk_sso_checked=1",
}


def _channel_parameter(url: str) -> tuple[str, str]:
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname
        not in {"dzen.ru", "www.dzen.ru", "m.dzen.ru", "zen.yandex.ru"}
        or parsed.username
        or parsed.password
        or parsed.port
    ):
        raise ValueError("Invalid Dzen channel URL")
    parts = parsed.path.strip("/").split("/")
    if len(parts) == 2 and parts[0] == "id" and re.fullmatch(r"[0-9a-f]{24}", parts[1]):
        return "channel_id", parts[1]
    if (
        len(parts) == 1
        and re.fullmatch(r"[a-zA-Z0-9_-]+", parts[0])
        and parts[0] not in {"id", "video", "media", "a", "b", "shorts", "news"}
    ):
        return "channel_name", parts[0]
    raise ValueError("Invalid Dzen channel URL")


async def resolve_channel(url: str) -> tuple[str, str]:
    try:
        key, value = _channel_parameter(url)
    except ValueError as error:
        raise FeedUnavailable(url, "invalid_channel_url") from error
    if key == "channel_name":
        return key, value

    # The API requires the channel name when /id/ redirects to a named channel.
    try:
        response = await asyncio.to_thread(
            requests.head,
            f"{_BASE_URL}/id/{value}",
            headers=_HEADERS,
            allow_redirects=True,
            timeout=20,
        )
        response.raise_for_status()
        return _channel_parameter(response.url)
    except (requests.RequestException, ValueError) as error:
        raise FeedUnavailable(url, "channel_resolution_failed") from error


async def channel_videos(url: str, channel: tuple[str, str], content_type: str) -> dict:
    key, value = channel
    query = urlencode(
        {key: value, "content_type": content_type, "sort_type": "regular"}
    )
    try:
        return await HttpService.get_json(
            f"{_BASE_URL}/api/web/v1/channel?{query}",
            headers=_HEADERS,
            expected_status=200,
        )
    except HttpRequestError as error:
        raise FeedUnavailable(url, "http_request_failed") from error
    except ValueError as error:
        raise FeedUnavailable(url, "invalid_channel_response") from error


async def video_description(url: str) -> str:
    try:
        # Some video pages exceed aiohttp's default response header limit.
        response = await asyncio.to_thread(
            requests.get, url, headers=_HEADERS, timeout=20
        )
        response.raise_for_status()
        page = response.text
        match = re.search(r'"videoMetaResponse"\s*:\s*', page)
        if match is None:
            raise ValueError("Missing video metadata")
        metadata, _ = json.JSONDecoder().raw_decode(page[match.end() :])
        if not isinstance(metadata, dict):
            raise TypeError("Invalid video metadata")
        description = metadata.get("description", "")
        if not isinstance(description, str):
            raise TypeError("Invalid video description")
        return description.strip()
    except (requests.RequestException, ValueError, TypeError) as error:
        raise FeedUnavailable(url, "video_metadata_unavailable") from error
