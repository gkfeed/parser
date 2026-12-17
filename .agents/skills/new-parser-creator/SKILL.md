---
name: new-parser-creator
description: Use when adding a feed parser or subscription type.
---

- Try the intended subscription URL. Check RSS, Atom, or HTTP before using Selenium.
- Reuse HTTP and item hooks from the closest parser. Register the type in `ParserId` and `Parser`.
- Use stable item hashes and existing scheduling hooks. Keep routine parser additions out of the dispatcher, workers, Redis, and database.
- Raise on failed requests or invalid responses. Return `[]` for confirmed empty feeds.
- Start with the default live integration test in `tests/parsers/test_web.py`. In `tests/parsers/test_<source>.py`, pass the feed's `type`, `parser`, and one representative public subscription URL to the shared `fetch_items` fixture with `indirect=True`. Assert that it returns items. The fixture checks item hashes.
- Add assertions or cases for source-specific behavior only when the task calls for them or the default test misses a concrete regression. The default live test uses the real source without a local server or HTTP monkeypatch.
- Run `make test-integration FILE=tests/parsers/test_<source>.py` and use `$parser-verification`.
- Leave `README.md` unchanged when adding a parser.
