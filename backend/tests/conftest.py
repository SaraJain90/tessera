import os
from collections.abc import AsyncIterator

import pytest
from psycopg import AsyncConnection
from psycopg.rows import dict_row

ADMIN_URL = os.environ.get("TESSERA_ADMIN_DATABASE_URL")

requires_db = pytest.mark.skipif(not ADMIN_URL, reason="TESSERA_ADMIN_DATABASE_URL is not set")


async def connect_admin() -> AsyncConnection:
    assert ADMIN_URL
    return await AsyncConnection.connect(ADMIN_URL, row_factory=dict_row, autocommit=True)


@pytest.fixture
async def admin_conn() -> AsyncIterator[AsyncConnection]:
    async with await connect_admin() as conn:
        yield conn
