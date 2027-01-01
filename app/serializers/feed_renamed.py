from datetime import UTC, datetime

from app.serializers.feed import Item
from app.serializers.feed_notice import FEED_RENAMED_FRAGMENT


def build_feed_renamed_item(old_name: str, new_name: str, new_url: str) -> Item:
    now = datetime.now(UTC)
    year, week, _ = now.isocalendar()
    return Item(
        title=f"🔁 {old_name} is now {new_name}",
        text=(
            "This Instagram profile was renamed. "
            "Update the subscription to keep receiving posts."
        ),
        date=now,
        # Clients recognize the fragment and take the new profile URL from the link.
        link=new_url + FEED_RENAMED_FRAGMENT,
        # Remind once a week until the subscription is updated.
        hash=f"feed-renamed:{new_name}:{year}-{week}",
    )
