# Feed context comes from items, not from parser memory

Any worker can take the next poll of a feed, and workers have no database access, so a parser cannot remember anything itself. When a parser needs to know a feed's past, it declares how many recent items it needs, and the dispatcher sends their links with the task. We chose this because the items are already stored: it needs no new storage or cleanup, and feeds that do not ask for context cost nothing.

## Considered Options

- **Free-form strings returned to the parser.** We built this as `markers`, saved in `item_hash` with a `marker:` prefix, and dropped it before release. The dispatcher stored data it could not interpret, every poll of every feed paid for a query, one limit had to fit all parsers, and the parser role cannot delete old rows.
- **One replaceable state per feed.** This removes the limit and the cleanup, but it needs a migration and still makes the dispatcher carry opaque data for a rare case.

## Consequences

- Context can be empty: the feed is new, or the user deleted its items. Parsers must work without it.
- A parser can only learn what item links reveal. Messages for the user stay ordinary items, and signals for the dispatcher stay explicit result fields such as `retry_at`.
