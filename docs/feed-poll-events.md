# Subscription poll event contract

The dispatcher records a `failed` event when a feed reaches three consecutive
worker-reported poll failures. It records a `recovered` event on the next valid
poll result, including one with no items. A success before the third failure
resets the streak without an event. A later episode can produce both events again.

The parser worker reports failures through the broker's existing
`/submit_error` endpoint. The dispatcher counts the worker's `failed` payload
and structured `feed_unavailable` errors, including errors that request a
specific retry time. Unclaimed tasks, broker errors, timeouts, invalid task
input, and result validation or submission failures leave the streak and the
last success unchanged.

## Database

`gkfeed/infra` owns the tables and grants. Migration `20261224083921` adds
`feed_poll_state` and `feed_poll_event`. See the
[parser contract](https://github.com/gkfeed/infra/blob/master/contracts/parser.md).

State and events change in one transaction. The dispatcher saves items first,
then the poll outcome, then the next run time. If a write fails, the feed stays
due and is polled again. Saving the same items twice has no effect.

Run a single dispatcher. Parallel dispatchers could count one failure period
several times or record duplicate events.

## Consumption

The API must authorize the feed owner by joining `feed_poll_event.feed_id` to
`feed.id` and filtering on `feed.user_id`. Each event has a stable `id` that
consumers can persist for deduplication. Process events for a feed in `id` order.
IDs across feeds may commit out of order. Feed deletion cascades to its poll
state and events.

Use `feed_title` as plain text in the message. Failure events have a safe
`reason` selected from fixed strings. Any unrecognized worker reason maps to
a generic message. `last_success_at` is the recorded UTC time of the previous
successful result, or null when the parser has no recorded success. The
recovery message can use `feed_title` and `occurred_at`.

The current [gkfeed API](https://github.com/gkfeed/api) exposes publications
through its item endpoints. Its v2 sync reads `item_changes`. The current
[Telegram bot](https://github.com/gakawarstone/gkbot) reads the v1 publication
list. Neither reads `feed_poll_event`. Delivery requires an authenticated
feed-event API and a consumer that stores delivered IDs and handles retries.
