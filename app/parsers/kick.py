import re
from datetime import UTC, timedelta
from html import escape
from typing import override
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel

from app.extensions.parsers.base import BaseFeed
from app.extensions.parsers.exceptions import FeedUnavailable
from app.serializers.feed import Item
from app.services.hash import HashService
from app.services.http import HttpRequestError, HttpService


class _Thumbnail(BaseModel):
    src: str


class _Livestream(BaseModel):
    id: int
    session_title: str
    created_at: AwareDatetime
    thumbnail: _Thumbnail | None = None


class _LivestreamResponse(BaseModel):
    # Required, but null while the channel is offline.
    data: _Livestream | None


class KickFeed(BaseFeed):
    empty_result_delay = timedelta(minutes=5)
    success_result_delay = timedelta(hours=1)

    @override
    async def _parse_items(self) -> list[Item]:
        channel = self._channel()
        stream = await self._livestream(channel)
        return [self._stream_item(channel, stream)] if stream else []

    async def _livestream(self, channel: str) -> _Livestream | None:
        try:
            response = await HttpService.get_json(
                f"https://kick.com/api/v2/channels/{channel}/livestream",
                expected_status=200,
            )
        except HttpRequestError as exc:
            reason = f"kick_http_{exc.status}" if exc.status else "kick_request_failed"
            raise FeedUnavailable(self.feed.url, reason) from exc
        return _LivestreamResponse.model_validate(response).data

    def _stream_item(self, channel: str, stream: _Livestream) -> Item:
        started_at = stream.created_at.astimezone(UTC)
        # The repository also deduplicates stored items by title, link, and text.
        text = (
            f"{escape(stream.session_title)} · Started {started_at:%Y-%m-%d %H:%M:%S} "
            "UTC"
        )
        if stream.thumbnail:
            src = escape(stream.thumbnail.src, quote=True)
            text = f'<img src="{src}" alt="Kick stream"><br>{text}'
        return Item(
            title=f"{channel}: {stream.session_title}",
            text=text,
            date=started_at,
            link=f"https://kick.com/{channel}",
            hash=HashService.hash_str(str(stream.id)),
        )

    def _channel(self) -> str:
        url = urlsplit(self.feed.url)
        channel = url.path.strip("/")
        if url.netloc.lower() not in {"kick.com", "www.kick.com"} or not re.fullmatch(
            r"[\w-]+", channel, re.ASCII
        ):
            raise FeedUnavailable(self.feed.url, "kick_invalid_channel_url")
        return channel
