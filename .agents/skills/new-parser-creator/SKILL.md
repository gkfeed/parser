---
name: new-parser-creator
description: Add a new feed parser or subscription type to the gkfeed/parser repository. Use for source selection, parser implementation and registration, and the shared live integration test.
---

# Create a feed parser

## Start with the feed contract

- Confirm the URL a subscriber will paste and what should produce a new item. Try the user-provided URL when available. Choose an existing parser for comparison based on its transport and item identity.
- Check whether an RSS or Atom feed, a public API, or plain HTTP provides the required items before choosing Selenium. Use the existing RSS support when it fits. Check that the source works without a personal account or a locally authenticated browser session for a public feed.

## Use the existing parser hooks

- Implement the feed in `app/parsers/` with the base class or extensions used by the closest parser. For HTML, use `HttpParserExtension.get_soup()` or `get_html()` and validate the expected response in `_validate_html` before it is cached. Use `PostToItemsMixin` for lists of posts and implement its title, text, link, and date hooks as needed. For a source with a separate API client, follow the existing client pattern in `app/services/`.
- Construct the parser with `Feed` and return `Item` values through `_parse_items()` or the inherited implementation. Register the persisted type in `ParserId` in `app/core/parser_id.py` and in `Parser` in `app/parsers/__init__.py`. `worker_kind` determines routing through the existing registry.
- Use the shared item hashing and deduplication path. Choose a stable source ID or canonical link for a post, or include the event fields that should trigger another notification when the same URL is reused. For example, a Steam wishlist item identifies a deal by app, market, price, discount, and end time. Keep polling timestamps out of that identity.
- Set a source-specific polling interval through `empty_result_delay` and `success_result_delay` when the defaults do not fit. Epic giveaways use 12 hours for both. Let the existing worker handle failures and retries. Keep dispatcher, worker, Redis, and database changes out of a routine parser addition. Consider them only when the requested behavior requires a shared change.
- Return an empty list when the source confirms there are no matching items. Raise on failed requests, invalid responses, or missing required data. Keep extraction short and flat, using guard clauses and reusing a DOM node within the same parse when that improves readability.

## Test through the normal entry point

- Add one parametrized live integration test under `tests/parsers/` using the shared `fetch_items` fixture with `indirect=True`. Pass the registered type, parser class, and real feed URL as in `test_dzen.py` or `test_steam_wishlist.py`. The fixture calls `create_parser`, runs the parser, and checks for missing, duplicate, or changed item hashes. Assert meaningful returned `Item` fields and allow an empty result only when the source can legitimately have no items.
- Keep the live source path intact. Use the shared fixture and avoid a private test harness, mocked source responses in place of the live test, or assertions about internal calls. Run `make test-integration FILE=tests/parsers/test_<source>.py` and report any upstream blocker separately from the result of `make test`.
- Use `$parser-verification` after code changes. Keep the diff focused on the parser, its registration, and its test. Update the README only on request. For a new type the frontend needs to expose, include the exact type ID, accepted URL or fixed shortcut URL, and any visibility requirement in the handoff. Handle frontend changes in a separate PR when requested. Follow `AGENTS.md` for the PR base.
