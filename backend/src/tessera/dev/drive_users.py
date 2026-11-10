import asyncio
import logging
import sys
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import get_settings

log = logging.getLogger("tessera.drive_users")

# Kept apart from the seed tenants, so `make seed` and the tests never wipe real Drive data.
DRIVE_TENANT = UUID("00000000-0000-0000-0000-000000000003")


async def add_users(conn: AsyncConnection, tenant_id: UUID, emails: list[str]) -> None:
    async with conn.transaction():
        for email in emails:
            await conn.execute(
                "INSERT INTO users (tenant_id, email) VALUES (%s, %s) "
                "ON CONFLICT (tenant_id, email) DO NOTHING",
                (tenant_id, email.strip().lower()),
            )


async def _main(emails: list[str]) -> None:
    url = get_settings().admin_database_url
    if not url:
        raise SystemExit("TESSERA_ADMIN_DATABASE_URL is not set")
    async with await AsyncConnection.connect(url, row_factory=dict_row, autocommit=True) as conn:
        await conn.execute(
            "INSERT INTO tenants (id, name) VALUES (%s, 'Drive workspace') "
            "ON CONFLICT (id) DO NOTHING",
            (DRIVE_TENANT,),
        )
        await add_users(conn, DRIVE_TENANT, emails)
    log.info("Drive workspace users: %s", ", ".join(e.lower() for e in emails))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    emails = sys.argv[1:]
    if not emails or not all("@" in e for e in emails):
        raise SystemExit('usage: make drive-users EMAILS="a@gmail.com b@gmail.com"')
    asyncio.run(_main(emails))
