# 0013: The server syncs Drive and Notion itself, with logins kept encrypted in the database

**Status:** accepted, 2026-12-21

## Context

Until now every crawl ran from a laptop with `make crawl` and `make crawl-notion`, writing to the
live database through an SSH tunnel. New documents, edits and sharing changes reached Tessera only
when someone remembered to do that. Sharing changes matter most: a document unshared in Drive
stayed searchable for its old readers until the next manual crawl.

Two facts shape the design:

- **Notion rotates refresh tokens.** Each refresh returns a new token and invalidates the old one.
  Whoever refreshes must save the new token at once, or the next sync fails. The laptop scripts
  write it back to `backend/.env`; a container can't usefully do that.
- **Google expires Drive logins after 7 days** while the OAuth app is in Testing mode. Publishing
  it needs Google's review, because reading Drive is a restricted scope.

## Options

1. A cron job on the server running the laptop scripts. Rejected: tokens rotate into a file inside
   a container, failures are invisible, and there's no way to ask for a sync now.
2. Live incremental sync (Drive changes API, Notion polling) straight away. Deferred: the roadmap's
   weeks 5 to 6, and it needs the same login handling first.
3. The worker runs full crawls on a schedule and on request, keeps logins encrypted in the
   database, and records each outcome for the admin page. Chosen.

## Decision

- `connector_secrets` (`007_sync.sql`) holds the refresh tokens, encrypted with Fernet. The key,
  `TESSERA_SECRETS_KEY`, is given only to the worker. The API role has no grant on the table.
- The first time, the worker imports the logins from `backend/.env.sync`. After that the database
  copy wins, because rotation has made the file's copy stale. A rotated Notion token is saved
  before anything else can fail.
- The worker syncs each configured source every `TESSERA_SYNC_INTERVAL_MINUTES` (60 by default),
  counting failed attempts too, so an expired login isn't retried every few seconds.
- Admins press **Sync now** (`tessera_admin_request_sync`, checked in the database like every admin
  action). Two presses queue one sync. A request whose worker died is picked up after two hours.
- Change events still run before any sync, so permission changes are never stuck behind a crawl.
- Each attempt records `last_attempt_at`, `last_error` and `notice` in `sync_cursors`. Errors are
  written in words an admin can act on, never the raw error, which can contain tokens.
- A member whose Notion login expired gets no Notion pages (fail closed, as before), and the
  admin page says so instead of hiding it.
- A failed sync keeps what the last good sync saved: `full_crawl` only marks documents missing
  after a complete crawl.

## Consequences

- Once the server holds the Notion logins, **don't crawl Notion from the laptop into the live
  database**. Each side would rotate the token and lock the other out.
- The Drive login still expires weekly until the OAuth app is published or moved to a Workspace
  org as an internal app. The admin page shows it; reconnecting is an operator step until the
  "Connect" buttons (admin phase 3).
- The worker keeps its own copy of the embedding model in memory, about 1.2 GB more on the server.
- A full crawl re-embeds every document each time. Fine at this size; incremental sync replaces
  it later.
- The Drive connector reads every Google Doc the connected account can see, not one folder.
  Scoping to chosen folders comes with the "Connect Drive" flow.
