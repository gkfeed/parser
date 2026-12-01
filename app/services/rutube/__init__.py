import json
import re
from urllib.parse import urlsplit

from yt_dlp.utils import js_to_json

from app.extensions.parsers.exceptions import FeedUnavailable
from app.services.http import HttpRequestError, HttpService


class RutubeClient:
    def __init__(self, url: str) -> None:
        self.url = url

    async def videos(self) -> list[dict]:
        channel_id = await self._channel_id()
        url = f"https://rutube.ru/api/video/person/{channel_id}/?page=1&per_page=20"
        data = json.loads(await self._get(url))
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise TypeError("Invalid RuTube video listing")
        if not isinstance(data.get("has_next"), bool):
            raise TypeError("Invalid RuTube pagination")
        if not all(isinstance(video, dict) for video in data["results"]):
            raise ValueError("Invalid RuTube video entry")
        return data["results"]

    async def _channel_id(self) -> str:
        parsed = urlsplit(self.url)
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
        page = (await self._get(f"https://rutube.ru/u/{match.group(1)}/")).decode(
            "utf-8"
        )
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

    async def _get(self, url: str) -> bytes:
        try:
            return await HttpService.get(url)
        except HttpRequestError as error:
            raise FeedUnavailable(self.url, "rutube_request_failed") from error
