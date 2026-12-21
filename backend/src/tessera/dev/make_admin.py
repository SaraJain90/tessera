"""Make a member an admin of their community: make admin EMAIL=you@gmail.com TENANT=<tenant id>.

Only the operator grants admin, never the site (docs/decisions/0012).
"""

import asyncio
import sys
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import get_settings


async def make_admin(conn: AsyncConnection, tenant_id: UUID, email: str) -> bool:
    """False when the email isn't a member of that community."""
    cur = await conn.execute(
        "UPDATE users SET is_admin = true WHERE tenant_id = %s AND email = %s RETURNING id",
        (tenant_id, email.lower()),
    )
    return await cur.fetchone() is not None


async def _main(email: str, tenant_id: UUID) -> None:
    url = get_settings().admin_database_url
    if not url:
        raise SystemExit("TESSERA_ADMIN_DATABASE_URL is not set")
    async with await AsyncConnection.connect(url, row_factory=dict_row, autocommit=True) as conn:
        if not await make_admin(conn, tenant_id, email):
            raise SystemExit(f"{email} is not a member of {tenant_id}, add them first")
    print(f"{email} is now an admin of {tenant_id}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: make admin EMAIL=you@gmail.com TENANT=<tenant id>")
    asyncio.run(_main(sys.argv[1], UUID(sys.argv[2])))
