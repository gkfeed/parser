import re
from datetime import UTC, datetime
from typing import override
from urllib.parse import urlsplit
from xml.etree import ElementTree

from app.extensions.parsers.exceptions import FeedUnavailable
from app.parsers.web import WebFeed
from app.serializers.feed import Item
from app.services.rss import RSSParser

ATOM = "{http://www.w3.org/2005/Atom}"


class GithubFeed(WebFeed):
    def _releases_url(self) -> str:
        url = urlsplit(self.feed.url)
        path = url.path.removesuffix("/")
        if (
            url.scheme not in ("http", "https")
            or url.netloc.lower() != "github.com"
            or not re.fullmatch(r"/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", path)
            or path.endswith(("/.", "/.."))
        ):
            raise FeedUnavailable(self.feed.url, "invalid_github_repository_url")
        return f"https://github.com{path}/releases.atom"

    @override
    async def _parse_items(self) -> list[Item]:
        url = self._releases_url()
        content = await RSSParser.fetch_bytes(url)
        try:
            root = ElementTree.fromstring(content)
            if root.tag != f"{ATOM}feed" or not root.findtext(f"{ATOM}id"):
                raise ValueError("Expected a GitHub Atom feed")
            return [self._item(entry) for entry in root.findall(f"{ATOM}entry")]
        except (ElementTree.ParseError, LookupError, ValueError) as exc:
            raise FeedUnavailable(url, "invalid_github_releases_feed") from exc

    @staticmethod
    def _item(entry: ElementTree.Element) -> Item:
        def field(name: str) -> str:
            return entry.findtext(f"{ATOM}{name}", "")

        title = field("title").strip()
        guid = field("id").strip()
        alternate = entry.find(f"{ATOM}link[@rel='alternate']")
        link = alternate.get("href", "").strip() if alternate is not None else ""
        date = datetime.fromisoformat(field("published") or field("updated"))
        if not (title and guid and link) or date.tzinfo is None:
            raise ValueError("Incomplete GitHub release")
        return Item(
            title=title,
            text=field("content") or field("summary"),
            date=date.astimezone(UTC),
            link=link,
            guid=guid,
        )
