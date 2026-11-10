from uuid import UUID

from psycopg import AsyncConnection

from tessera.dev.drive_users import add_users

from .conftest import requires_db

pytestmark = requires_db


async def test_adding_users_twice_keeps_one_lowercase_row_each(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add_users(admin_conn, tenant_id, ["Rahul@Gmail.com", "zoya@gmail.com"])
    await add_users(admin_conn, tenant_id, ["rahul@gmail.com"])

    cur = await admin_conn.execute(
        "SELECT email FROM users WHERE tenant_id = %s ORDER BY email", (tenant_id,)
    )
    assert [r["email"] for r in await cur.fetchall()] == ["rahul@gmail.com", "zoya@gmail.com"]
