# 10: Remove the dead parser context and data channel

**What to build:** Remove parser infrastructure that exists only for tests and make parser tests exercise the same construction path used at runtime.

**Status**

The worker and parser integration fixture use `create_parser(feed)`. Task 04
owns the separate scheduling policy change. The dispatcher still reads the
current cache intervals.

`make test` passes. `make lint` reports the same three `ty` diagnostics on
existing `pytest.skip()` calls as `dev`.

- [x] Production code has one parser registry and construction path.
- [x] Parser constructors no longer accept or mutate an unconsumed generic data dictionary.
- [x] Cache and hashing configuration remains available through typed parser configuration or behavior.
- [x] Parser tests use the runtime parser path without a test-only production abstraction.
- [x] Existing parser integration scenarios remain covered.
- [ ] `make lint` and `make test` pass.
