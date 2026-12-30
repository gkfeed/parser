import re
from datetime import UTC, datetime

from app.serializers.feed import Feed, Item

_SAFE_REASONS = {
    "authentication_required": "The source requires authentication.",
    "browser_action_failed": "The source page did not respond as expected.",
    "browser_challenge": "The source requires a browser verification check.",
    "browser_load_error": "The source page could not be loaded.",
    "cloudflare_challenge": "The source requires a browser verification check.",
    "challenge_required": "The source requires a browser verification check.",
    "empty_unverified": "The source returned a page without any content.",
    "http_request_failed": "The source could not be reached.",
    "http_status_401": "The source requires authentication.",
    "http_status_403": "The source denied access.",
    "http_status_404": "The source could not be found.",
    "http_status_410": "The source is no longer available.",
    "http_status_429": "The source is limiting requests.",
    "image_download_failed": "An image from the source could not be downloaded.",
    "media_hash_error": "The uploaded media could not be read back.",
    "media_loading_timeout": "The source did not finish loading its media.",
    "media_loading_unverified": "The source did not finish loading its media.",
    "media_upload_error": "The media could not be uploaded to our storage.",
    "missing_content": "The source did not return the expected content.",
    "not_found": "The source could not find this profile.",
    "parser_failed": "The parser crashed while reading the source.",
    "private": "This profile is private.",
    "private_profile": "This profile is private.",
    "profile_lookup_failed": (
        "The stories service could not find this profile. "
        "It may have been renamed or deleted."
    ),
    "profile_unavailable": (
        "Instagram did not show this profile. "
        "It may be deleted, renamed or hidden from logged-out visitors."
    ),
    "rate_limited": "The source is limiting requests.",
    "reddit_mirrors_exhausted": "None of the Reddit mirrors returned this feed.",
    "repeated_empty_results": (
        "The source has reported no content many times in a row. "
        "The profile may be inactive, or the source may be failing."
    ),
    "restricted_profile": (
        "This profile exists, but Instagram shows its posts only to logged-in users."
    ),
    "rss_html_response": "The source returned a web page instead of an RSS feed.",
    "rss_invalid_document": "The source returned an invalid RSS feed.",
    "search_result_timeout": "The stories service did not answer in time.",
    "source_blocked": "The source denied access.",
    "stories_media_timeout": "The stories service did not answer in time.",
    "stories_tab_disabled": "The stories service does not offer stories here.",
    "tiktok_profile_empty_unverified": "TikTok returned a profile without videos.",
    "tiktok_profile_extraction_failed": "The TikTok profile could not be read.",
    "tiktok_profile_restricted": "The source restricts access to this profile.",
    "tiktok_profile_unavailable": (
        "TikTok did not return this profile. It may be private, renamed or deleted."
    ),
    "username_reassigned": (
        "This username now belongs to a different Instagram profile. "
        "To follow it, delete this feed and subscribe again."
    ),
    "upstream_error": "The stories service reported an error.",
    "upstream_error_page": "The source returned an error page.",
    "upstream_http_error": "The source returned an error page.",
}
_UNKNOWN_REASON = "The parser could not read the source"


def _describe(reason: str) -> str:
    if reason in _SAFE_REASONS:
        return _SAFE_REASONS[reason]
    # Codes are safe to show. Anything else might carry a URL or credentials.
    if re.fullmatch(r"[a-z0-9_]{1,64}", reason):
        return f"{_UNKNOWN_REASON} ({reason})."
    return f"{_UNKNOWN_REASON}."


def build_feed_error_item(feed: Feed, reason: str) -> Item:
    now = datetime.now(UTC)
    return Item(
        title=f"⚠️ {feed.title} is not updating",
        text=_describe(reason),
        date=now,
        # The fragment lets clients tell this item from a publication.
        link=f"{feed.url}#feed-error",
        # At most one error item per feed a day, even after a dispatcher restart.
        hash=f"feed-error:{now.date()}",
    )
