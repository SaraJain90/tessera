import asyncio
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from psycopg import AsyncConnection

from tessera.worker.queue import ChangeEvent, drain, enqueue, process_one

from .conftest import connect_admin, requires_db

pytestmark = requires_db

MAX_ATTEMPTS = 5


@pytest.fixture
async def tenant_id(admin_conn: AsyncConnection) -> AsyncIterator[UUID]:
    await admin_conn.execute("DELETE FROM change_events")
    cur = await admin_conn.execute("INSERT INTO tenants (name) VALUES ('queue') RETURNING id")
    tenant = (await cur.fetchone())["id"]
    yield tenant
    await admin_conn.execute("DELETE FROM tenants WHERE id = %s", (tenant,))


async def add(
    conn: AsyncConnection, tenant_id: UUID, kind: str, external_id: str, key: str | None = None
) -> bool:
    return await enqueue(
        conn,
        tenant_id=tenant_id,
        source="google",
        kind=kind,
        external_id=external_id,
        dedupe_key=key,
    )


async def event_row(conn: AsyncConnection) -> dict:
    cur = await conn.execute("SELECT * FROM change_events")
    return await cur.fetchone()


async def test_acl_events_run_before_content(admin_conn: AsyncConnection, tenant_id: UUID) -> None:
    await add(admin_conn, tenant_id, "content", "doc-1")
    await add(admin_conn, tenant_id, "content", "doc-2")
    await add(admin_conn, tenant_id, "acl", "doc-3")
    seen: list[str] = []

    async def record(conn: AsyncConnection, event: ChangeEvent) -> None:
        seen.append(event.external_id)

    assert await drain(admin_conn, record, MAX_ATTEMPTS) == 3
    assert seen == ["doc-3", "doc-1", "doc-2"]


async def test_redelivered_webhook_is_stored_once(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    assert await add(admin_conn, tenant_id, "acl", "doc-1", key="drive-42") is True
    assert await add(admin_conn, tenant_id, "acl", "doc-1", key="drive-42") is False


async def test_failed_handler_undoes_its_writes_and_backs_off(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add(admin_conn, tenant_id, "acl", "doc-1")

    async def explode(conn: AsyncConnection, event: ChangeEvent) -> None:
        await conn.execute("INSERT INTO tenants (name) VALUES ('half-applied')")
        raise RuntimeError("source API timed out")

    assert await process_one(admin_conn, explode, MAX_ATTEMPTS) is True

    cur = await admin_conn.execute("SELECT count(*) AS n FROM tenants WHERE name = 'half-applied'")
    assert (await cur.fetchone())["n"] == 0
    event = await event_row(admin_conn)
    assert event["attempts"] == 1
    assert event["processed_at"] is None
    assert "source API timed out" in event["last_error"]
    assert await process_one(admin_conn, explode, MAX_ATTEMPTS) is False


async def test_event_stops_after_max_attempts(admin_conn: AsyncConnection, tenant_id: UUID) -> None:
    await add(admin_conn, tenant_id, "acl", "doc-1")
    await admin_conn.execute("UPDATE change_events SET attempts = %s", (MAX_ATTEMPTS,))

    async def never(conn: AsyncConnection, event: ChangeEvent) -> None:
        raise AssertionError("dead letters must not run")

    assert await process_one(admin_conn, never, MAX_ATTEMPTS) is False


async def test_two_workers_never_claim_the_same_event(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add(admin_conn, tenant_id, "acl", "doc-1")
    await add(admin_conn, tenant_id, "acl", "doc-2")
    claimed = asyncio.Event()
    release = asyncio.Event()
    seen: list[str] = []

    async def hold(conn: AsyncConnection, event: ChangeEvent) -> None:
        seen.append(event.external_id)
        claimed.set()
        await release.wait()

    async def record(conn: AsyncConnection, event: ChangeEvent) -> None:
        seen.append(event.external_id)

    first = asyncio.create_task(process_one(admin_conn, hold, MAX_ATTEMPTS))
    await claimed.wait()
    try:
        async with await connect_admin() as other:
            # Without SKIP LOCKED the second worker waits on the first and this times out.
            await asyncio.wait_for(process_one(other, record, MAX_ATTEMPTS), timeout=5)
    finally:
        release.set()
        await first

    assert seen == ["doc-1", "doc-2"]


async def test_crash_mid_handler_leaves_event_pending(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add(admin_conn, tenant_id, "acl", "doc-1")

    async def crash(conn: AsyncConnection, event: ChangeEvent) -> None:
        await conn.execute("INSERT INTO tenants (name) VALUES ('half-applied')")
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await process_one(admin_conn, crash, MAX_ATTEMPTS)

    cur = await admin_conn.execute("SELECT count(*) AS n FROM tenants WHERE name = 'half-applied'")
    assert (await cur.fetchone())["n"] == 0
    event = await event_row(admin_conn)
    assert event["attempts"] == 0
    assert event["processed_at"] is None
