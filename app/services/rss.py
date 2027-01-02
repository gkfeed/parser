import re
from datetime import datetime
from html import escape
from typing import Literal
from xml.etree import ElementTree
from xml.parsers import expat

import structlog
from bs4 import BeautifulSoup

from app.extensions.parsers.exceptions import FeedUnavailable
from app.serializers.feed import Item
from app.services.http import HttpRequestError, HttpService
from app.services.rss_http import http_unavailable
from app.utils.datetime import parse_datetime
from app.utils.logging import url_log_fields

logger = structlog.get_logger(__name__)
ContentSource = Literal["description", "encoded", "enclosure"]
CONTENT_ENCODED = "{http://purl.org/rss/1.0/modules/content/}encoded"
DC_DATE = "{http://purl.org/dc/elements/1.1/}date"
MEDIA_CONTENT = "{http://search.yahoo.com/mrss/}content"
MEDIA_DESCRIPTION = "{http://search.yahoo.com/mrss/}description"
BLOCK_TAGS = "br, p, div, li, blockquote, pre, h1, h2, h3, h4, h5, h6, tr, figure"
MAX_GENERATED_TITLE_LENGTH = 200
RSS_1_NAMESPACE = "{http://purl.org/rss/1.0/}"
RDF_ROOT = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF"
# RFC 822 named zones have fixed offsets in RSS, independent of the host timezone.
RSS_ZONE_OFFSETS = {
    "UT": "+0000",
    "GMT": "+0000",
    "EST": "-0500",
    "EDT": "-0400",
    "CST": "-0600",
    "CDT": "-0500",
    "MST": "-0700",
    "MDT": "-0600",
    "PST": "-0800",
    "PDT": "-0700",
}


def _parse_rss_date(value: str) -> datetime:
    # A parenthesized label must not override an explicit numeric offset.
    value = re.sub(r"([+-]\d{2}:?\d{2})\s*\([A-Z]{1,5}\)\s*$", r"\1", value)
    parts = value.rsplit(maxsplit=1)
    if len(parts) == 2 and parts[1] in RSS_ZONE_OFFSETS:
        value = f"{parts[0]} {RSS_ZONE_OFFSETS[parts[1]]}"
    return parse_datetime(value)


class RSSParseError(ValueError):
    def __init__(
        self, reason: str, xml_error: ElementTree.ParseError | None = None
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.xml_error_code = xml_error.code if xml_error is not None else None
        self.xml_error = (
            expat.ErrorString(xml_error.code) if xml_error is not None else None
        )
        self.line: int | None
        self.column: int | None
        self.line, self.column = (
            xml_error.position if xml_error is not None else (None, None)
        )


class _DocumentBuilder(ElementTree.TreeBuilder):
    """Remember the root even when strict XML parsing fails later in the body."""

    root_tag: str | None = None

    def start(self, tag: str, attrs: dict[str, str]) -> ElementTree.Element:
        if self.root_tag is None:
            self.root_tag = tag
        return super().start(tag, attrs)

    @property
    def is_html(self) -> bool:
        return (
            self.root_tag is not None
            and self.root_tag.rsplit("}", 1)[-1].lower() == "html"
        )


def _text(element: ElementTree.Element, name: str, default: str = "") -> str:
    child = element.find(name)
    return default if child is None else "".join(child.itertext())


def _description(
    element: ElementTree.Element, priority: tuple[ContentSource, ...]
) -> str:
    # Accept both the RSS content module and the unqualified encoded variant.
    encoded = next(
        (child for child in element if child.tag in (CONTENT_ENCODED, "encoded")),
        None,
    )
    enclosure = element.find("enclosure")
    enclosure_url = enclosure.get("url", "") if enclosure is not None else ""
    sources = {
        "description": _text(element, "description"),
        "encoded": "".join(encoded.itertext()) if encoded is not None else "",
        # Keep the historical image markup, including for untyped enclosures.
        "enclosure": (
            f'<img src="{escape(enclosure_url, quote=True)}" alt="" />'
            if enclosure_url.strip()
            else ""
        ),
    }
    return next((sources[source] for source in priority if sources[source].strip()), "")


def _media_images(element: ElementTree.Element) -> str:
    return "".join(
        f'<img src="{escape(media.get("url", ""), quote=True)}" '
        f'alt="{escape(_text(media, MEDIA_DESCRIPTION), quote=True)}" />'
        for media in element.findall(MEDIA_CONTENT)
        if media.get("url", "").strip()
        and (
            media.get("medium") == "image" or media.get("type", "").startswith("image/")
        )
    )


def _title_from_text(text: str) -> str:
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup.select(BLOCK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    lines = (line.strip() for line in soup.get_text().splitlines())
    title = next((line for line in lines if line), "")
    return title[:MAX_GENERATED_TITLE_LENGTH].rstrip()


def _item_elements(root: ElementTree.Element) -> list[ElementTree.Element]:
    is_rdf = root.tag == RDF_ROOT
    if is_rdf:
        # Only RSS 1.0 qualifies its core elements, so drop that namespace.
        for element in root.iter():
            element.tag = element.tag.removeprefix(RSS_1_NAMESPACE)

    channels = root.findall("channel")
    if (root.tag != "rss" and not is_rdf) or len(channels) != 1:
        raise RSSParseError("rss_invalid_document")
    # RSS 1.0 items are siblings of the channel, not its children.
    return (root if is_rdf else channels[0]).findall("item")


def _parse_item(
    element: ElementTree.Element,
    index: int,
    *,
    content_priority: tuple[ContentSource, ...],
    default_title: str,
) -> dict[str, str]:
    item = {
        "title": _text(element, "title", default_title),
        "link": _text(element, "link"),
        "description": _description(element, content_priority),
        # RSS 1.0 dates items with dc:date. Its rdf:about is not used as a guid:
        # that would change the hashes of items that were already delivered.
        "pub_date": _text(element, "pubDate") or _text(element, DC_DATE),
        "guid": _text(element, "guid"),
    }
    # RSS 2.0 allows items without a title. An empty one is still an error.
    if not item["title"] and element.find("title") is None:
        item["description"] = item["description"] or _media_images(element)
        item["title"] = _title_from_text(item["description"]) or item["link"]
    for field in ("title", "link", "pub_date"):
        if not item[field].strip():
            raise ValueError(f"RSS item {index}: missing or empty {field}")
    try:
        _parse_rss_date(item["pub_date"])
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"RSS item {index}: invalid pubDate: {exc}") from exc
    return item


class RSSParser:
    @staticmethod
    async def fetch_bytes(url: str, headers: dict[str, str] | None = None) -> bytes:
        try:
            response = await HttpService.get_response(
                url, headers=HttpService.headers if headers is None else headers
            )
        except HttpRequestError as exc:
            raise FeedUnavailable(url, "http_request_failed") from exc
        if not 200 <= response.status < 300:
            raise http_unavailable(url, response)
        return response.content

    @staticmethod
    async def parse_items(url: str) -> list[Item]:
        return RSSParser.items_from_feed(await RSSParser.parse_feed(url))

    @staticmethod
    def items_from_feed(
        feed: list[dict[str, str]], *, include_guid: bool = True
    ) -> list[Item]:
        return [
            Item(
                title=item["title"],
                link=item["link"],
                text=item["description"],
                date=_parse_rss_date(item["pub_date"]),
                guid=item.get("guid", "") if include_guid else None,
            )
            for item in feed
        ]

    @staticmethod
    async def parse_feed(url: str) -> list[dict[str, str]]:
        content = await RSSParser.fetch_bytes(url)
        try:
            return RSSParser.parse_bytes(content)
        except RSSParseError as exc:
            safe_url = url_log_fields(url)
            logger.warning(
                "rss_parse_failed",
                **safe_url,
                reason=exc.reason,
                response_bytes=len(content),
                xml_error_code=exc.xml_error_code,
                xml_error=exc.xml_error,
                xml_line=exc.line,
                xml_column=exc.column,
            )
            raise FeedUnavailable(safe_url["url"], exc.reason) from exc

    @staticmethod
    def parse_bytes(
        content: bytes,
        *,
        content_priority: tuple[ContentSource, ...] = (
            "description",
            "encoded",
            "enclosure",
        ),
        default_title: str = "",
    ) -> list[dict[str, str]]:
        """Parse RSS without fetching it; content priorities belong to the caller.

        Web prefers description. Sasflix supplies encoded/enclosure/description
        to preserve its existing image fallback. CDATA/escaped HTML stays intact.
        """
        builder = _DocumentBuilder()
        try:
            root = ElementTree.fromstring(
                content, parser=ElementTree.XMLParser(target=builder)
            )
        except ElementTree.ParseError as exc:
            reason = "rss_invalid_xml"
            if exc.code in (
                expat.errors.codes[expat.errors.XML_ERROR_UNKNOWN_ENCODING],
                expat.errors.codes[expat.errors.XML_ERROR_INCORRECT_ENCODING],
            ):
                reason = "rss_invalid_encoding"
            if builder.is_html:
                reason = "rss_html_response"
            raise RSSParseError(reason, exc) from exc
        except (LookupError, ValueError) as exc:
            raise RSSParseError("rss_invalid_encoding") from exc

        if builder.is_html:
            raise RSSParseError("rss_html_response")
        items = []
        for index, element in enumerate(_item_elements(root), start=1):
            items.append(
                _parse_item(
                    element,
                    index,
                    content_priority=content_priority,
                    default_title=default_title,
                )
            )
        return items
