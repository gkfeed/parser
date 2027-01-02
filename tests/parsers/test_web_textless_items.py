from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from app.parsers.web import WebFeed
from app.serializers.feed import Feed, Item

LINK = "https://example.com/1"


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
        items = "".join(
            f"<item><guid>post-{i}</guid><link>https://example.com/{i}</link>"
            f"<pubDate>Thu, 22 Oct 2026 08:00:00 GMT</pubDate>{body}</item>"
            for i, body in enumerate(bodies, start=1)
        )
        pages.append(
            (
                "<rss version='2.0' xmlns:media='http://search.yahoo.com/mrss/'>"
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


async def parse(url: str) -> list[Item]:
    return await WebFeed(Feed(id=1, title="RSS", type="web", url=url)).items


async def test_textless_item_is_titled_by_its_link(serve_rss):
    textless, regular = await parse(serve_rss("", "<description>Hello</description>"))

    assert (textless.title, textless.text) == (LINK, "")
    assert (regular.title, regular.text) == ("Hello", "Hello")


@pytest.mark.parametrize(
    ("body", "text"),
    [
        pytest.param("<description> \n </description>", "", id="blank-description"),
        pytest.param(
            "<description>&lt;p&gt;&lt;img src='a.png'/&gt;&lt;/p&gt;</description>",
            "<p><img src='a.png'/></p>",
            id="image-only",
        ),
        pytest.param(
            "<enclosure url='https://example.com/a.png'/>",
            '<img src="https://example.com/a.png" alt="" />',
            id="enclosure",
        ),
    ],
)
async def test_item_without_words_is_titled_by_its_link(serve_rss, body, text):
    (item,) = await parse(serve_rss(body))

    assert (item.title, item.text) == (LINK, text)


async def test_textless_item_shows_attached_images(serve_rss):
    (item,) = await parse(
        serve_rss(
            "<description/>"
            "<media:content url='https://example.com/a.png?x=1&amp;y=2' "
            "type='image/png' medium='image'>"
            "<media:description>A &quot;cat&quot;</media:description></media:content>"
            "<media:content url='https://example.com/b.jpg' type='image/jpeg'/>"
            "<media:content url='https://example.com/c.mp4' type='video/mp4' "
            "medium='video'/>"
        )
    )

    assert item.title == LINK
    assert item.text == (
        '<img src="https://example.com/a.png?x=1&amp;y=2" alt="A &quot;cat&quot;" />'
        '<img src="https://example.com/b.jpg" alt="" />'
    )


@pytest.mark.parametrize(
    ("body", "text"),
    [
        ("<title>Title</title>", ""),
        ("<description>Text</description>", "Text"),
    ],
)
async def test_attached_images_do_not_change_other_items(serve_rss, body, text):
    media = "<media:content url='https://example.com/a.png' medium='image'/>"
    (item,) = await parse(serve_rss(body + media))

    assert item.text == text
