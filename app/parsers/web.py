from typing import override
from urllib.parse import urlsplit, urlunsplit

from app.core.worker_kind import WorkerKind
from app.extensions.parsers.hash import ItemsHashExtension
from app.extensions.parsers.http import HttpParserExtension
from app.serializers.feed import Item
from app.services.hash import HashService
from app.services.rss import RSSParser


class WebFeed(ItemsHashExtension, HttpParserExtension):
    worker_kind = WorkerKind.LIGHT

    @override
    async def _generate_hash(self, item: Item) -> str:
        if item.guid:
            return HashService.hash_str(item.guid)
        return HashService.hash_str(item.title + item.text)

    async def _parse_items(self) -> list[Item]:
        url = urlsplit(self.feed.url)
        parts = url.path.strip("/").split("/")
        if (
            url.scheme in ("http", "https")
            and url.netloc.lower() == "github.com"
            and len(parts) in (2, 3)
            and all(parts)
            and (len(parts) == 2 or parts[2] in ("releases", "releases.atom"))
        ):
            path = f"/{parts[0]}/{parts[1]}/releases.atom"
            feed_url = urlunsplit((url.scheme, url.netloc, path, url.query, ""))
            return RSSParser.items_from_feed(
                await RSSParser.parse_feed(feed_url, atom=True)
            )
        return await RSSParser.parse_items(self.feed.url)
