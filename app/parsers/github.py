import re
from datetime import UTC, datetime
from typing import override
from urllib.parse import urlsplit
from xml.etree import ElementTree

from app.core.worker_kind import WorkerKind
from app.extensions.parsers.exceptions import FeedUnavailable
from app.extensions.parsers.hash import ItemsHashExtension
from app.serializers.feed import Item
from app.services.hash import HashService
from app.services.http import HttpRequestError, HttpService

ATOM = {"": "http://www.w3.org/2005/Atom"}


class GithubFeed(ItemsHashExtension):
    worker_kind = WorkerKind.LIGHT

    def _releases_url(self) -> str:
        url = urlsplit(self.feed.url)
        path = re.fullmatch(r"/([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)/?", url.path)
        if (
            url.scheme not in ("http", "https")
            or url.netloc.lower() != "github.com"
            or path is None
            or path[1].endswith(("/.", "/.."))
        ):
            raise FeedUnavailable(self.feed.url, "invalid_github_repository_url")
        return f"https://github.com/{path[1]}/releases.atom"

    @override
    async def _parse_items(self) -> list[Item]:
        url = self._releases_url()
        try:
            response = await HttpService.get_response(url)
        except HttpRequestError as exc:
            raise FeedUnavailable(url, "http_request_failed") from exc
        if not 200 <= response.status < 300:
            raise FeedUnavailable(url, f"http_status_{response.status}")

        try:
            root = ElementTree.fromstring(response.content)
            if root.tag != f"{{{ATOM['']}}}feed" or not root.findtext(
                "id", namespaces=ATOM
            ):
                raise ValueError("Expected a GitHub Atom feed")
            return [_release_item(entry) for entry in root.findall("entry", ATOM)]
        except (ElementTree.ParseError, LookupError, ValueError) as exc:
            raise FeedUnavailable(url, "invalid_github_releases_feed") from exc


def _release_item(entry: ElementTree.Element) -> Item:
    title = entry.findtext("title", "", ATOM).strip()
    guid = entry.findtext("id", "", ATOM).strip()
    alternate = entry.find("link[@rel='alternate']", ATOM)
    link = alternate.get("href", "").strip() if alternate is not None else ""
    timestamp = entry.findtext("published", "", ATOM) or entry.findtext(
        "updated", "", ATOM
    )
    date = datetime.fromisoformat(timestamp)
    if not (title and guid and link) or date.tzinfo is None:
        raise ValueError("Incomplete GitHub release")
    return Item(
        title=title,
        text=entry.findtext("content", "", ATOM) or entry.findtext("summary", "", ATOM),
        date=date.astimezone(UTC),
        link=link,
        guid=guid,
        hash=HashService.hash_str(guid),
    )
