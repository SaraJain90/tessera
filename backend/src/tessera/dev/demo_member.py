"""Let a real Google account sign in to the demo community, with every group: make demo-member."""

import asyncio
import sys
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import get_settings
from tessera.dev.demo_community import DEMO_TENANT


async def add_member(conn: AsyncConnection, tenant_id: UUID, email: str) -> int:
    """Returns how many groups the user is in afterwards."""
    async with conn.transaction():
        cur = await conn.execute(
            "INSERT INTO users (tenant_id, email) VALUES (%s, %s) "
            "ON CONFLICT (tenant_id, email) DO UPDATE SET email = EXCLUDED.email RETURNING id",
            (tenant_id, email.lower()),
        )
        user_id = (await cur.fetchone())["id"]
        cur = await conn.execute(
            "INSERT INTO group_members (group_id, user_id) "
            "SELECT id, %s FROM groups WHERE tenant_id = %s "
            "ON CONFLICT DO NOTHING",
            (user_id, tenant_id),
        )
        cur = await conn.execute(
            "SELECT count(*) AS n FROM group_members WHERE user_id = %s", (user_id,)
        )
        return (await cur.fetchone())["n"]


async def _main(email: str) -> None:
    url = get_settings().admin_database_url
    if not url:
        raise SystemExit("TESSERA_ADMIN_DATABASE_URL is not set")
    async with await AsyncConnection.connect(url, row_factory=dict_row) as conn:
        groups = await add_member(conn, DEMO_TENANT, email)
    if groups == 0:
        raise SystemExit("the demo community has no groups yet, run make demo-load first")
    print(f"{email} can sign in to the demo community, in {groups} groups")


if __name__ == "__main__":
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        raise SystemExit("usage: make demo-member EMAIL=you@gmail.com")
    asyncio.run(_main(sys.argv[1]))
