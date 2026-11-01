# 0003: Postgres as the change queue

**Status:** accepted, 2026-10-29

## Context

Webhooks and polling produce change events: content edits, permission changes, deletions and
group membership changes. Permission events must never wait behind a burst of edits.

## Decision

A `change_events` table is the queue.

- Workers claim the next event with `ORDER BY priority, received_at ... FOR UPDATE SKIP LOCKED`.
- `priority` is a generated column: 0 for permission-related events, 1 for content.
- The handler's writes and `processed_at` commit in one transaction. A failure rolls back the
  handler's writes (savepoint), records the error and backs off exponentially.
- After 5 attempts an event becomes a dead letter and is skipped.
- `dedupe_key` is unique, so a webhook delivered twice is enqueued once.
- An insert trigger fires `pg_notify`, so idle workers wake immediately instead of polling.

## Alternatives considered

- **Redis Streams:** consumer groups and blocking reads work well, but an event and the index
  change it causes would live in two systems. A crash between them loses or repeats work.
- **Kafka:** what Notion uses at their scale. Far more than this project needs.

## Consequences

- One fewer system to run, and exactly-once application of each change within Postgres.
- Throughput is bounded by Postgres. That's thousands of events a second, well past what this
  project will see. Revisit at multi-company scale.
