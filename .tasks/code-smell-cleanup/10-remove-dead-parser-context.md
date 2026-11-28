# 10: Remove the dead parser context and data channel

**What to build:** Remove parser infrastructure that exists only for tests and make parser tests exercise the same construction path used at runtime.

**Blocked by:** 04: Encapsulate parser scheduling policy.

**Status:** partial, compatible runtime transition implemented

The worker uses `create_parser(feed)` and typed `retry_at`. The dispatcher
still reads the existing TTL attributes while task 04 is open.

Final removal requires migrating `FakeDispatcher` and the existing test callers
that pass `{}` to parser constructors.

- [ ] Production code has one parser registry and construction path.
- [ ] Parser constructors no longer accept or mutate an unconsumed generic data dictionary.
- [x] Cache and hashing configuration remains available through typed parser configuration or behavior.
- [ ] Parser tests use the runtime parser path without a test-only production abstraction.
- [x] Existing parser integration scenarios remain covered.
- [ ] `make lint` and `make test` pass.
