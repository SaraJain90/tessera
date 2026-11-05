import asyncio
from uuid import UUID

from psycopg import AsyncConnection

from tessera.worker.main import run
from tessera.worker.queue import enqueue

from .conftest import requires_db

pytestmark = requires_db


async def test_new_event_wakes_idle_worker(admin_conn: AsyncConnection, tenant_id: UUID) -> None:
    # The idle wait is far longer than the deadline, so only the notification can wake it.
    worker = asyncio.create_task(run(asyncio.Event(), idle_wait=60))
    await asyncio.sleep(0.5)
    try:
        await enqueue(
            admin_conn, tenant_id=tenant_id, source="google", kind="acl", external_id="doc-1"
        )
        async with asyncio.timeout(3):
            while True:
                cur = await admin_conn.execute(
                    "SELECT count(*) AS n FROM change_events WHERE processed_at IS NOT NULL"
                )
                if (await cur.fetchone())["n"] == 1:
                    break
                await asyncio.sleep(0.05)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
