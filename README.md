# parser
gkfeed parser

## Branches and releases

Start work from the latest `origin/dev` and open pull requests against `dev`.
For an approved release, run `make merge-to-prod`. It fast-forwards `prod`
to the latest published `dev` without switching your local branch. If the
branches have diverged, the command stops. Reconcile them in `dev` first.

A push to `prod` runs checks and deploys the checked commit. Manual deployments
also require selecting `prod`.

## Kleinanzeigen search links

Kleinanzeigen search links are unsupported. Public search pages expose listing
IDs and prices, but Kleinanzeigen requires written consent for automated
collection. Its `robots.txt` excludes search URLs with price and radius filters
for generic crawlers. [Terms of use](https://themen.kleinanzeigen.de/nutzungsbedingungen/)
[robots.txt](https://www.kleinanzeigen.de/robots.txt)

Kleinanzeigen offers alerts through its saved searches.
[Kleinanzeigen Help Center](https://hilfe.kleinanzeigen.de/hc/de/articles/17102975598492)

## Setup

### Database schema

[`gkfeed/infra`](https://github.com/gkfeed/infra) owns and prepares the PostgreSQL
schema. An operator must apply its migrations before deploying the parser,
following the [infra migration policy](https://github.com/gkfeed/infra/blob/master/docs/migrations.md).
The parser has no schema migration commands and does not execute DDL.

With the application environment configured, check schema compatibility before
starting the parser:

```bash
.venv/bin/python -m app.run.check_schema_compatibility
```

This read-only check queries `public.schema_migrations` for the parser's minimum
migration ID, currently `20260904184133`, or a later ID. It accepts later
compatible migrations and exits with status 1 if the registry is missing,
unreadable, or too old. It never applies migrations or repairs the schema.
Use a database identity with the `gkfeed_parser` role provisioned by infra.

## Environment Variables

The application requires several environment variables to be set (typically in a `.env` file).

Logging is configured with two optional variables:

- `LOG_LEVEL` controls application verbosity and defaults to `INFO`. Supported
  values are `DEBUG`, `INFO`, `WARNING`, `ERROR`, and `CRITICAL`.
- `LOG_FORMAT` controls the output renderer and defaults to `logfmt`. Supported
  values are `logfmt` and `json`.

Invalid values stop the application during startup rather than silently falling
back to a different logging configuration.

## YouTube search feeds

Create a feed of type `yt` and use the YouTube search URL as its address. In the
feed picker, select **YouTube** and paste the URL from a search on youtube.com.
For example, use the [search for Factorio Space Age на русском](https://www.youtube.com/results?search_query=Factorio+Space+Age+%D0%BD%D0%B0+%D1%80%D1%83%D1%81%D1%81%D0%BA%D0%BE%D0%BC).

The first successful poll records the video IDs without publishing items. Later
polls add videos published after that first poll began. The feed uses the same
item format as YouTube channel feeds, with the channel name, video title,
publication time and a watch link. A confirmed empty search initializes the
feed. Failed polls leave its baseline and seen IDs intact.

The parser polls every three hours after a success. It searches YouTube directly
with the `after:` operator and checks publication times on the watch pages.
Each poll overlaps the previous 72 hours and checks up to 60 search results.
YouTube ranks the results itself and can index videos late. Broad queries can
exceed the result limit, and outages longer than the lookback can leave gaps.
Scheduled premieres and streams in progress are eligible after they finish and
appear with a publication time.

## Worker Parser Configuration

Worker parser types are configured in `app/configs/workers.py`.

- `worker_light` handles one light-parser task at a time in each container.
  Run more light containers to process tasks concurrently.
- `worker_http` handles the HTTP parsers formerly assigned to heavy, one task
  at a time.
- `worker_browser` handles Selenium parsers, one task at a time, and owns one
  Grid slot.

Each worker runs in its own container. Feed types and broker function names are
unchanged. Multiple light containers can process feeds of the same parser type.

For example, run three light containers locally:

```bash
docker compose up -d --scale worker_light=3 worker_light
```

Use the production overlay when scaling on the server:

```bash
docker compose -f docker-compose.yml -f docker-compose.production.yml up -d --scale worker_light=3 worker_light
```

To skip parser types in all workers, add them to `ignored_parser_types`:

```python
ignored_parser_types = {Parser.YT, Parser.REZKA_COLLECTION}
```

To host Instagram Stories photos and MP4s on gkupload, set `GKUPLOAD_URL` to the
public gkupload origin and `UPLOADS_JWT_SECRET` to its service signing secret in
the parser's environment. New gkupload links expire after 48 hours. The parser
falls back to Catbox and Litterbox if gkupload cannot handle a file.

## Feed context

Workers keep nothing between polls. A parser that needs to know a feed's past sets
`context_item_links` to the number of recent items it wants. The dispatcher then
sends their distinct links in `self.feed.context.item_links`, without feed notices
such as "not updating". The list is empty for new feeds and after the user deletes
the items, so a parser must work without it. See the
[decision record](docs/adr/0001-feed-context-from-items.md) and the
[glossary](GLOSSARY.md).

## Renamed Instagram profiles

Instagram does not say what a missing profile is called now, but a post always
shows its author's current username. The `inst` parser gets links to 12 earlier
posts as feed context. If the profile is unavailable, or shows none of these posts,
the parser opens up to three of them. When at least two name the same new username
and none names the old one, it adds an item that links to
`https://www.instagram.com/<new>#feed-renamed` and does not add posts from whoever
uses the old username now. Clients use this fragment to offer the replacement. The
item can return once a week until the subscription URL changes.

If the posts do not settle it, the feed works as if there were no context, and the
posts are not opened again for a day. So posts from a new owner of the old username
can get into the feed when the earlier posts cannot be opened.

## Steam Popular New Releases

Use the feed type `steam:popular-new` with `https://store.steampowered.com/`.
Add `?cc=DE` to use the German storefront. The default storefront is `US`.
The HTTP worker checks the signed-out homepage tab once an hour. It reads the
tab and its product data in one request and applies Steam's guest selection
rules. Account settings and ownership of base games can change which DLC Steam
shows after sign-in.

Items use the UTC release date when Steam lists a full date, and the time
of discovery otherwise. The item text records the storefront's formatted price,
including the currency shown by Steam, and any discount at discovery. A product
is saved once per feed by its Steam URL type and ID, even if it leaves the tab,
returns later, or changes price. If Steam returns the tab with an empty list,
the next check follows the regular schedule. Source failures use retry backoff.

## Docker worker logs

Docker workers append their stdout and stderr to persistent text files:

- `~/.local/share/gkfeed/logs/worker_light.txt`
- `~/.local/share/gkfeed/logs/worker_http.txt`
- `~/.local/share/gkfeed/logs/worker_browser.txt`

The output is also available through `docker compose logs`. Set `WORKER_LOG_DIR`
before starting Docker Compose to store the files in a different directory:

```bash
WORKER_LOG_DIR=/path/to/logs docker compose up -d
```

## Production Docker deployment

Production combines `docker-compose.yml` with
`docker-compose.production.yml`. The production overlay connects the parser to
the external `gkfeed-infra_default` network and uses the official multi-architecture
Chromium image. Chrome and Chromium are pinned to release `4.48.0-20260905` and
their image digests. The browser services are opt-in through the `browser`
profile in both Compose files. Normal server deployments do not start or pull
the browser.

Remote Selenium commands do not retry transport failures. Session cleanup waits
up to 10 seconds for `quit()`. If it fails, the browser worker requests recovery
through the shared `selenium_recovery` volume and waits up to 30 seconds for Grid
readiness. Chrome's watchdog restarts the container if the failed session still
occupies a slot, or Grid is unreachable. It ignores requests for sessions that
have already ended. This does not require access to the Docker socket.

Cleanup and recovery emit `selenium_quit_failed`, `selenium_grid_recovered`,
`selenium_grid_recovery_failed`, and `selenium_grid_restart_requested` events with
the session ID. Stories blocks `player.avplayer.com` before loading the page as
a temporary workaround for the advertising iframe hang.

ChromeDriver waits for pending navigations before each command, for up to 300
seconds by default. The remote command timeout is 60 seconds, so a page that never
finishes loading also blocks `quit()`. VK limits page loading to 30 seconds. In
`vk_browser_unavailable`, `load_event_fired=False` means that loading was cut short.

`make docker-update` pulls the current branch, recreates the Compose project,
and starts the dispatcher, light worker, HTTP worker, and Redis. The browser worker
and Chrome belong to the optional `browser` profile and are excluded from a normal
deployment.

Start or stop the browser worker and Chrome locally with:

```bash
make docker-browser-start
make docker-browser-stop
```

Before switching an existing installation, stop its old `worker_light` and
`worker_heavy` containers. Do not run the old heavy worker alongside the new
browser worker: both would try to own the same Grid. `make docker-update` removes
orphaned containers from the old configuration. On the local host, use
`docker compose up -d --remove-orphans worker_light worker_http` after stopping
the old workers, then `make docker-browser-start` if browser processing is needed.

### Redis cache expiry

Legacy temporary entries keep their `__timestamp` deadline and gain a Redis
TTL on the next temporary write. Expired legacy pairs can remain on disk.
After all workers update, use `SCAN` to find legacy `*__timestamp` keys if
cleanup is needed. `WATCH` both keys, confirm they have no TTL and the stored
deadline has passed, then delete the pair in `MULTI` / `EXEC`. A concurrent write
aborts the deletion. Keep active entries, including Instagram cooldowns and backoff.

### Database configuration

Set `DB_URL` in the parser's local `.env` to the externally managed PostgreSQL
database. The parser normalizes the standard PostgreSQL schemes to use the
asyncpg driver.

Accepted formats:

- `postgres://user:password@host:port/dbname`
- `postgresql://user:password@host:port/dbname`
- `postgresql+asyncpg://user:password@host:port/dbname`

Use an operator-provisioned LOGIN that inherits the `gkfeed_parser` role, which
has no schema-creation privileges. See the infra
[application role contract](https://github.com/gkfeed/infra/blob/master/docs/application-roles.md).
Keep credentials outside Git and percent-encode special characters in the URL.
For production Compose, the database host is `postgres` on port `5432`.

Before starting or updating the parser, apply migrations in `gkfeed/infra`,
run the schema check using the production network, then run `make docker-update`:

```bash
docker compose -f docker-compose.yml -f docker-compose.production.yml run --build --rm --no-deps dispatcher python -m app.run.check_schema_compatibility
```
