import asyncio
import hashlib
import logging
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.acl.principals import ANYONE, domain_principal, group_principal, user_principal
from tessera.config import get_settings

log = logging.getLogger("tessera.seed")

TENANT = UUID("00000000-0000-0000-0000-000000000001")
OTHER_TENANT = UUID("00000000-0000-0000-0000-000000000002")
ADITI = UUID("00000000-0000-0000-0000-00000000a001")
RAHUL = UUID("00000000-0000-0000-0000-00000000a002")
ZOYA = UUID("00000000-0000-0000-0000-00000000a003")
CORE_TEAM = UUID("00000000-0000-0000-0000-00000000b001")

USERS = [
    (ADITI, "aditi@college.edu"),
    (RAHUL, "rahul@college.edu"),
    (ZOYA, "zoya.guest@gmail.com"),
]

# (external_id, title, text, principals). Tests search for words unique to each document.
DOCS: list[tuple[str, str, str, list[str]]] = [
    (
        "doc-sponsor-contracts",
        "Sponsor contracts 2026",
        "Acme Corp sponsor payment for the annual fest is 2.5 lakh rupees, due 15 January.",
        [user_principal(ADITI)],
    ),
    (
        "doc-fest-budget",
        "Fest budget plan",
        "Fest budget: stage and sound 80,000, food stalls 45,000, decorations 20,000.",
        [group_principal(CORE_TEAM)],
    ),
    (
        "doc-volunteer-schedule",
        "Volunteer schedule",
        "Volunteer shifts for the fest start at 9 am at the main gate. Desk opens at 8.",
        [domain_principal("college.edu")],
    ),
    (
        "doc-guest-welcome",
        "Guest speaker welcome pack",
        "Welcome to the fest. Your talk is in Hall B at 11 am. Parking is behind the library.",
        [user_principal(ZOYA), group_principal(CORE_TEAM)],
    ),
    (
        "doc-public-faq",
        "Fest FAQ",
        "The fest is open to all students. Entry is free with a college ID.",
        [ANYONE],
    ),
    (
        "doc-orphan",
        "Unsynced draft",
        "This draft has no permissions synced yet and must never appear for anyone.",
        [],
    ),
]


async def _insert_doc(
    conn: AsyncConnection,
    tenant_id: UUID,
    external_id: str,
    title: str,
    text: str,
    principals: list[str],
) -> None:
    cur = await conn.execute(
        "INSERT INTO documents (tenant_id, source, external_id, title, url) "
        "VALUES (%s, 'google', %s, %s, %s) RETURNING id",
        (tenant_id, external_id, title, f"https://example.test/{external_id}"),
    )
    doc_id = (await cur.fetchone())["id"]
    for principal in principals:
        await conn.execute(
            "INSERT INTO doc_acl (doc_id, tenant_id, principal) VALUES (%s, %s, %s)",
            (doc_id, tenant_id, principal),
        )
    await conn.execute(
        "INSERT INTO chunks (doc_id, tenant_id, ord, text, span_hash, principals) "
        "VALUES (%s, %s, 0, %s, %s, %s)",
        (doc_id, tenant_id, text, hashlib.sha256(text.encode()).hexdigest(), principals),
    )


async def seed(conn: AsyncConnection) -> None:
    async with conn.transaction():
        await conn.execute("DELETE FROM tenants WHERE id = ANY(%s)", ([TENANT, OTHER_TENANT],))
        await conn.execute(
            "INSERT INTO tenants (id, name, domains) VALUES (%s, 'Dev college club', %s)",
            (TENANT, ["college.edu"]),
        )
        await conn.execute(
            "INSERT INTO tenants (id, name) VALUES (%s, 'Rival club')", (OTHER_TENANT,)
        )
        for user_id, email in USERS:
            await conn.execute(
                "INSERT INTO users (id, tenant_id, email) VALUES (%s, %s, %s)",
                (user_id, TENANT, email),
            )
        await conn.execute(
            "INSERT INTO groups (id, tenant_id, source, external_id, name) "
            "VALUES (%s, %s, 'google', 'core-team@college.edu', 'Core team')",
            (CORE_TEAM, TENANT),
        )
        for user_id in (ADITI, RAHUL):
            await conn.execute(
                "INSERT INTO group_members (group_id, user_id) VALUES (%s, %s)",
                (CORE_TEAM, user_id),
            )
        for doc in DOCS:
            await _insert_doc(conn, TENANT, *doc)
        # An `anyone` grant in another tenant: must never reach this tenant's users.
        await _insert_doc(
            conn,
            OTHER_TENANT,
            "doc-rival-plans",
            "Rival plans",
            "Rival club roadmap, shared with everyone in their own workspace.",
            [ANYONE],
        )


async def _main() -> None:
    url = get_settings().admin_database_url
    if not url:
        raise ValueError("database URL is not set")
    async with await AsyncConnection.connect(url, row_factory=dict_row, autocommit=True) as conn:
        await seed(conn)
    log.info("seeded %s", ", ".join(email for _, email in USERS))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    asyncio.run(_main())
