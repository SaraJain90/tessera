import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.dev.seed import seed

APP_URL = os.environ.get("TESSERA_DATABASE_URL")
ADMIN_URL = os.environ.get("TESSERA_ADMIN_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not (APP_URL and ADMIN_URL),
    reason="TESSERA_DATABASE_URL and TESSERA_ADMIN_DATABASE_URL must both be set",
)


async def connect_admin() -> AsyncConnection:
    assert ADMIN_URL
    return await AsyncConnection.connect(ADMIN_URL, row_factory=dict_row, autocommit=True)


@pytest.fixture(scope="session")
async def seeded() -> None:
    async with await connect_admin() as conn:
        await seed(conn)


@pytest.fixture
async def admin_conn(seeded: None) -> AsyncIterator[AsyncConnection]:
    async with await connect_admin() as conn:
        yield conn


@pytest.fixture
async def app_conn(seeded: None) -> AsyncIterator[AsyncConnection]:
    assert APP_URL
    async with await AsyncConnection.connect(APP_URL, row_factory=dict_row) as conn:
        yield conn
        await conn.rollback()


@pytest.fixture
async def tenant_id(admin_conn: AsyncConnection) -> AsyncIterator[UUID]:
    await admin_conn.execute("DELETE FROM change_events")
    cur = await admin_conn.execute("INSERT INTO tenants (name) VALUES ('queue') RETURNING id")
    tenant = (await cur.fetchone())["id"]
    yield tenant
    await admin_conn.execute("DELETE FROM tenants WHERE id = %s", (tenant,))
