import json
import re
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, StrictBool
from yt_dlp.utils import js_to_json

from app.extensions.parsers.exceptions import FeedUnavailable
from app.services.http import HttpRequestError, HttpService


class RutubeVideo(BaseModel):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    title: str = Field(pattern=r"\S")
    description: str | None = None
    publication_ts: str | None = None
    created_ts: str | None = None


class _VideoPage(BaseModel):
    results: list[RutubeVideo]
    has_next: StrictBool


async def channel_videos(url: str) -> list[RutubeVideo]:
    try:
        channel_id = await _channel_id(url)
        data = await HttpService.get_json(
            f"https://rutube.ru/api/video/person/{channel_id}/?page=1&per_page=20",
            content_type=None,
            expected_status=200,
        )
        return _VideoPage.model_validate(data).results
    except HttpRequestError as error:
        raise FeedUnavailable(url, "rutube_request_failed") from error


async def _channel_id(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in {
        "rutube.ru",
        "www.rutube.ru",
    }:
        raise ValueError("Invalid RuTube channel URL")
    path = parsed.path.strip("/")
    match = re.fullmatch(r"(?:channel/(\d+)(?:/videos)?|video/person/(\d+))", path)
    if match:
        return match.group(1) or match.group(2)
    match = re.fullmatch(r"u/([\w-]+)(?:/videos)?", path, re.ASCII)
    if not match:
        raise ValueError("Unsupported RuTube channel URL")
    html = await HttpService.get(f"https://rutube.ru/u/{match.group(1)}/")
    page = html.decode("utf-8")
    state_match = re.search(r"window\.reduxState\s*=\s*", page)
    if not state_match:
        raise ValueError("RuTube channel page has no state")
    script = page[state_match.end() :].split("</script>", 1)[0].strip().rstrip(";")
    state = json.loads(js_to_json(script))
    queries = state.get("api", {}).get("queries", {})
    for key, value in queries.items():
        if not key.startswith("channelIdBySlug("):
            continue
        channel_id = value.get("data", {}).get("channel_id")
        if (
            isinstance(channel_id, int)
            and not isinstance(channel_id, bool)
            and channel_id > 0
        ):
            return str(channel_id)
    raise ValueError("RuTube channel page has no channel ID")
