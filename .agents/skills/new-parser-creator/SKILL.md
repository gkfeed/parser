---
name: new-parser-creator
description: Use when adding a feed parser or subscription type.
---

- Try the intended subscription URL. Check RSS, Atom, or HTTP before using Selenium.
- Reuse HTTP and item hooks from the closest parser. Register the type in `ParserId` and `Parser`.
- Use stable item hashes and existing scheduling hooks. Keep routine parser additions out of the dispatcher, workers, Redis, and database.
- Raise on failed requests or invalid responses. Return `[]` for confirmed empty feeds.
- Follow `tests/parsers/test_web.py` by default. Pass one public subscription URL to `fetch_items` (`indirect=True`) and assert a nonempty result. The fixture checks hashes.
- Run `make test-integration FILE=tests/parsers/test_<source>.py` and use `$parser-verification`.
- Leave `README.md` unchanged when adding a parser.
