from html import escape
from typing import override

from app.extensions.parsers.hash import ItemLinkHashExtension
from app.serializers.feed import Item
from app.services.rutube import channel_videos
from app.utils.datetime import constant_datetime, parse_datetime


class RutubeFeed(ItemLinkHashExtension):
    @override
    async def _parse_items(self) -> list[Item]:
        items: dict[str, Item] = {}
        for video in await channel_videos(self.feed.url):
            if video.id in items:
                continue

            date = video.publication_ts or video.created_ts
            text = escape(video.title)
            if video.description:
                text += "<br><br>" + escape(video.description).replace("\n", "<br>")
            items[video.id] = Item(
                title=video.title,
                text=text,
                date=parse_datetime(date) if date is not None else constant_datetime,
                link=f"https://rutube.ru/video/{video.id}/",
            )
        return list(items.values())
