_SAFE_REASONS = {
    "browser_challenge": "The source requires a browser verification check.",
    "browser_load_error": "The source page could not be loaded.",
    "cloudflare_challenge": "The source requires a browser verification check.",
    "http_request_failed": "The source could not be reached.",
    "http_status_401": "The source requires authentication.",
    "http_status_403": "The source denied access.",
    "http_status_404": "The source could not be found.",
    "http_status_410": "The source is no longer available.",
    "http_status_429": "The source is limiting requests.",
    "missing_content": "The source did not return the expected content.",
    "source_blocked": "The source denied access.",
    "tiktok_profile_restricted": "The source restricts access to this profile.",
}


def describe_poll_failure(reason: str) -> str:
    return _SAFE_REASONS.get(reason, "The parser could not read the source.")
