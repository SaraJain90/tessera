import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from psycopg import AsyncConnection

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChangeEvent:
    id: int
    tenant_id: UUID
    source: str
    kind: str
    external_id: str
    priority: int
    attempts: int
    received_at: datetime


Handler = Callable[[AsyncConnection, ChangeEvent], Awaitable[None]]


async def enqueue(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    source: str,
    kind: str,
    external_id: str,
    dedupe_key: str | None = None,
) -> bool:
    """False when `dedupe_key` was already seen, as with a redelivered webhook."""
    cur = await conn.execute(
        """
        INSERT INTO change_events (tenant_id, source, kind, external_id, dedupe_key)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (dedupe_key) DO NOTHING
        """,
        (tenant_id, source, kind, external_id, dedupe_key),
    )
    return cur.rowcount == 1


async def process_one(conn: AsyncConnection, handler: Handler, max_attempts: int) -> bool:
    """Run the next ready event in its own transaction. False if none is ready.

    `conn` must have no open transaction, or nothing here commits. See docs/decisions/0003.
    """
    async with conn.transaction():
        cur = await conn.execute(
            """
            SELECT id, tenant_id, source, kind, external_id, priority, attempts, received_at
            FROM change_events
            WHERE processed_at IS NULL AND attempts < %s AND not_before <= now()
            ORDER BY priority, received_at, id
            LIMIT 1
            FOR UPDATE SKIP LOCKED
            """,
            (max_attempts,),
        )
        row = await cur.fetchone()
        if row is None:
            return False
        event = ChangeEvent(**row)
        try:
            # The savepoint undoes the handler's writes but keeps the lock on the event.
            async with conn.transaction():
                await handler(conn, event)
        # Handlers call external APIs that fail in many ways. Any failure must count as an
        # attempt, or a bad event would retry forever and never reach the dead letter limit.
        except Exception as exc:
            log.warning(
                "event %s failed, attempt %s of %s: %s",
                event.id,
                event.attempts + 1,
                max_attempts,
                exc,
            )
            await conn.execute(
                """
                UPDATE change_events
                SET attempts = attempts + 1,
                    last_error = %s,
                    not_before = now() + make_interval(secs => power(2, attempts + 1))
                WHERE id = %s
                """,
                (f"{type(exc).__name__}: {exc}"[:2000], event.id),
            )
            return True
        await conn.execute(
            "UPDATE change_events SET processed_at = now(), attempts = attempts + 1 WHERE id = %s",
            (event.id,),
        )
        return True


async def drain(
    conn: AsyncConnection, handler: Handler, max_attempts: int, limit: int = 100
) -> int:
    claimed = 0
    while claimed < limit and await process_one(conn, handler, max_attempts):
        claimed += 1
    return claimed
