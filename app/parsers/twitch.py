import json
from datetime import UTC, timedelta

from app.core.worker_kind import WorkerKind
from app.extensions.parsers.hash import ItemsHashExtension
from app.serializers.feed import Item
from app.services.hash import HashService
from app.services.twitch import Twitch
from app.services.twitch.types import Stream


class TwitchFeed(ItemsHashExtension):
    worker_kind = WorkerKind.LIGHT
    empty_result_delay = timedelta(minutes=5)
    success_result_delay = timedelta(hours=1)

    async def _parse_items(self) -> list[Item]:
        stream = await Twitch.get_stream(self._streamer_name)
        return [self._get_stream_item(stream)] if stream else []

    def _get_stream_item(self, stream: Stream) -> Item:
        started_at = stream.started_at.astimezone(UTC)
        identity = json.dumps([self.feed.url, started_at.isoformat()])
        return Item(
            title=f"{stream.channel_name}: {stream.title}",
            # The repository also deduplicates stored items by title, link, and text.
            text=f"{stream.title} · Started {started_at:%Y-%m-%d %H:%M:%S} UTC",
            date=stream.started_at,
            link=self.feed.url,
            hash=HashService.hash_str(identity),
        )

    @property
    def _streamer_name(self) -> str:
        return self.feed.url.split("/")[-1]
