import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode, urlsplit

from app.utils.datetime import parse_datetime


@dataclass(frozen=True)
class SoundCloudTrack:
    id: str
    title: str
    description: str
    date: datetime
    url: str


class SoundCloudClient:
    api_base_url = "https://api-v2.soundcloud.com"

    def __init__(self, fetch: Callable[[str], Awaitable[bytes]]) -> None:
        self._fetch = fetch

    async def get_tracks(self, profile_url: str) -> list[SoundCloudTrack]:
        profile = urlsplit(profile_url)
        path = profile.path.strip("/")
        if (
            profile.scheme not in ("http", "https")
            or profile.hostname not in ("soundcloud.com", "www.soundcloud.com")
            or not re.fullmatch(r"[\w-]+(?:/tracks)?", path)
        ):
            raise ValueError("Expected a SoundCloud profile URL")
        profile_page = await self._fetch(
            f"https://soundcloud.com/{path.removesuffix('/tracks')}"
        )
        user_id, client_id = self.parse_profile(profile_page)
        query = urlencode(
            {"client_id": client_id, "limit": 50, "linked_partitioning": 1}
        )
        tracks_page = await self._fetch(
            f"{self.api_base_url}/users/{user_id}/tracks?{query}"
        )
        return self.parse_tracks(tracks_page)

    @staticmethod
    def parse_profile(response: bytes) -> tuple[str, str]:
        match = re.search(
            r"window\.__sc_hydration\s*=\s*(.*?);\s*</script>",
            response.decode("utf-8"),
            re.DOTALL,
        )
        if not match:
            raise ValueError("SoundCloud profile hydration is missing")
        try:
            hydration = {entry["hydratable"]: entry for entry in json.loads(match[1])}
            user_id = str(hydration["user"]["data"]["id"])
            client_id = hydration["apiClient"]["data"]["id"]
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid SoundCloud profile data") from exc
        if not user_id.isdecimal() or not isinstance(client_id, str) or not client_id:
            raise ValueError("Invalid SoundCloud profile data")
        return user_id, client_id

    @classmethod
    def parse_tracks(cls, response: bytes) -> list[SoundCloudTrack]:
        try:
            collection = json.loads(response)["collection"]
            if not isinstance(collection, list):
                raise TypeError("Expected a list of tracks")
            tracks = [cls._parse_track(entry) for entry in collection]
        except (KeyError, TypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Invalid SoundCloud track collection") from exc
        return list({track.id: track for track in tracks}.values())

    @staticmethod
    def _parse_track(data: dict) -> SoundCloudTrack:
        track_id = str(data["id"])
        title = data["title"]
        url = data["permalink_url"]
        date = data["display_date"]
        description = data.get("description")
        if (
            not track_id.isdecimal()
            or not isinstance(title, str)
            or not title.strip()
            or not isinstance(url, str)
            or not isinstance(date, str)
            or (description is not None and not isinstance(description, str))
        ):
            raise ValueError("Invalid SoundCloud track")
        permalink = urlsplit(url)
        if permalink.scheme != "https" or permalink.hostname != "soundcloud.com":
            raise ValueError("Invalid SoundCloud track permalink")
        return SoundCloudTrack(
            track_id, title, description or "", parse_datetime(date), url
        )
