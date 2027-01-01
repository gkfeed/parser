from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from xml.sax.saxutils import escape

import pytest

from app.parsers.sasflix import SasflixFeed
from app.parsers.web import WebFeed
from app.serializers.feed import Feed


def rss_item(number: int, body: str) -> str:
    return (
        f"<item><guid>post-{number}</guid>"
        f"<link>https://example.com/{number}</link>"
        f"<pubDate>Thu, 22 Oct 2026 08:00:00 GMT</pubDate>{body}</item>"
    )


def description(text: str) -> str:
    return f"<description>{escape(text)}</description>"


@pytest.fixture
def serve_rss():
    pages: list[bytes] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/rss+xml")
            self.send_header("Content-Length", str(len(pages[-1])))
            self.end_headers()
            self.wfile.write(pages[-1])

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def serve(*bodies: str) -> str:
        items = "".join(rss_item(i, body) for i, body in enumerate(bodies, start=1))
        pages.append(
            (
                "<rss version='2.0' "
                "xmlns:content='http://purl.org/rss/1.0/modules/content/'>"
                f"<channel><title>Channel</title>{items}</channel></rss>"
            ).encode()
        )
        return f"http://127.0.0.1:{server.server_port}"

    try:
        yield serve
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def web_feed(url: str) -> WebFeed:
    return WebFeed(Feed(id=1, title="RSS", type="web", url=url))


@pytest.mark.parametrize(
    ("text", "title"),
    [
        pytest.param(
            '<p>Hello <a href="https://example.com"><span>world</span></a>!</p>'
            "<p>Second paragraph</p>",
            "Hello world!",
            id="mastodon-paragraphs",
        ),
        pytest.param("<p>First<br />Second</p>", "First", id="line-break"),
        pytest.param("Intro<p>Body</p>", "Intro", id="text-before-block"),
        pytest.param(
            "\n  First line  \n\nSecond line\nhttps://example.com",
            "First line",
            id="bluesky-plain-text",
        ),
        pytest.param("I <3 RSS, 1 < 2\nmore", "I <3 RSS, 1 < 2", id="plain-less-than"),
        pytest.param(
            "<p>&nbsp;</p><p>Q&amp;A: it&#39;s &lt;b&gt;</p>",
            "Q&A: it's <b>",
            id="entities",
        ),
        pytest.param(f"<p>{'я' * 250}</p>", "я" * 200, id="long-text"),
        pytest.param('<img src="a.png"/><p>Caption</p>', "Caption", id="image-first"),
    ],
)
async def test_absent_title_is_first_line_of_text(serve_rss, text, title):
    (item,) = await web_feed(serve_rss(description(text))).items

    assert item.title == title
    assert item.text == text
    assert item.link == "https://example.com/1"
    assert item.guid == "post-1"


async def test_absent_title_uses_encoded_content_when_description_is_blank(serve_rss):
    url = serve_rss(
        "<description> </description>"
        "<content:encoded><![CDATA[<p>Article</p><p>Body</p>]]></content:encoded>"
    )

    (item,) = await web_feed(url).items

    assert item.title == "Article"
    assert item.text == "<p>Article</p><p>Body</p>"


async def test_untitled_item_does_not_affect_titled_items(serve_rss):
    titled = "<title> Titled &amp;amp; raw </title>" + description("<p>Text</p>")
    (expected,) = await web_feed(serve_rss(titled)).items

    first, second = await web_feed(
        serve_rss(titled, description("<p>Untitled</p>"))
    ).items

    assert first == expected
    assert first.title == " Titled &amp; raw "
    assert second.title == "Untitled"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("", id="no-description"),
        pytest.param(description(" \n "), id="blank-description"),
        pytest.param(description('<p><img src="a.png"/></p>'), id="image-only"),
        pytest.param("<enclosure url='https://example.com/a.png'/>", id="enclosure"),
        pytest.param("<title/>" + description("Text"), id="empty-title"),
        pytest.param("<title> </title>" + description("Text"), id="blank-title"),
    ],
)
async def test_item_without_usable_title_still_raises(serve_rss, body):
    with pytest.raises(ValueError, match="RSS item 1: missing or empty title"):
        await web_feed(serve_rss(body)).items


async def test_sasflix_keeps_its_default_title(serve_rss):
    url = serve_rss(description("<p>Text</p>"))
    feed = Feed(id=1, title="Sasflix", type="sasflix", url=url)

    (item,) = await SasflixFeed(feed).items

    assert item.title == "No Title"
    assert item.text == "<p>Text</p>"
