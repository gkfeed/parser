from datetime import timedelta

from app.parsers.telegram import TelegramFeed
from app.serializers.feed import Feed, Item

QUOTE = """
    <a class="tgme_widget_message_reply" href="https://t.me/channel/1">
      <div class="tgme_widget_message_author">
        <span class="tgme_widget_message_author_name">Channel</span></div>
      <div class="tgme_widget_message_text js-message_reply_text">Old news</div>
    </a>"""
PHOTO = """
    <a class="tgme_widget_message_photo_wrap"
      style="background-image:url('https://cdn.example/photo.jpg')"></a>"""


def message_text(html: str) -> str:
    return f'<div class="tgme_widget_message_text js-message_text">{html}</div>'


async def parse_post(body: str) -> Item:
    feed = TelegramFeed(
        Feed(id=1, title="Channel", type="telegram", url="https://t.me/channel")
    )
    page = f"""
        <div class="tgme_widget_message" data-post="channel/2">
          <div class="tgme_widget_message_bubble">{body}
            <time datetime="2027-01-02T10:00:00+00:00">10:00</time>
          </div>
        </div>"""
    feed.cache.set_with_expiry(
        "https://t.me/s/channel", page.encode(), timedelta(minutes=5)
    )
    (item,) = await feed.items
    return item


async def test_reply_has_its_own_text_instead_of_the_quote():
    own = message_text("<b>Update</b><br/>Details")

    reply = await parse_post(QUOTE + own)

    assert reply.title == "Update"
    assert reply.text == "<b>Update</b><br/>Details"
    assert reply == await parse_post(own)


async def test_reply_without_text_does_not_show_the_quote():
    reply = await parse_post(QUOTE + PHOTO)

    assert reply.title == "Telegram: channel"
    assert reply.text == '<img src="https://cdn.example/photo.jpg"/>'
