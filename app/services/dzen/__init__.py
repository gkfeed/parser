import asyncio
import json
import re
from urllib.parse import urlencode, urlsplit

import requests

from app.extensions.parsers.exceptions import FeedUnavailable
from app.services.http import HttpRequestError, HttpService


def channel_parameter(url: str) -> tuple[str, str]:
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


async def channel_videos(url: str, content_type: str) -> dict:
    key, value = channel_parameter(url)
    if key == "channel_id":
        try:
            response = await asyncio.to_thread(
                requests.head,
                f"https://dzen.ru/id/{value}",
                headers={
                    **HttpService.headers,
                    "Cookie": "zen_sso_checked=1; zen_vk_sso_checked=1",
                },
                allow_redirects=True,
                timeout=20,
            )
            response.raise_for_status()
            key, value = channel_parameter(response.url)
        except requests.RequestException as error:
            raise FeedUnavailable(url, "http_request_failed") from error
    query = urlencode(
        {key: value, "content_type": content_type, "sort_type": "regular"}
    )
    headers = {
        **HttpService.headers,
        "Cookie": "zen_sso_checked=1; zen_vk_sso_checked=1",
    }
    try:
        return await HttpService.get_json(
            f"https://dzen.ru/api/web/v1/channel?{query}", headers=headers
        )
    except HttpRequestError as error:
        raise FeedUnavailable(url, "http_request_failed") from error


async def video_description(url: str) -> str:
    headers = {
        **HttpService.headers,
        "Cookie": "zen_sso_checked=1; zen_vk_sso_checked=1",
    }
    try:
        response = await asyncio.to_thread(
            requests.get, url, headers=headers, timeout=20
        )
        response.raise_for_status()
        page = response.text
        match = re.search(r'"videoMetaResponse"\s*:\s*', page)
        if match is None:
            raise ValueError("Missing video metadata")
        metadata = json.JSONDecoder().raw_decode(page[match.end() :])[0]
        description = metadata.get("description", "")
        if not isinstance(description, str):
            raise TypeError("Invalid video description")
        return description.strip()
    except (requests.RequestException, ValueError, TypeError, AttributeError) as error:
        raise FeedUnavailable(url, "video_metadata_unavailable") from error
