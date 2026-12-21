"""Which of the communities this site serves a signed-in email belongs to."""

from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection

from tessera.config import get_settings


@dataclass(frozen=True)
class Community:
    tenant_id: UUID
    name: str
    # Admin of this community. Admin of one says nothing about another.
    is_admin: bool = False


def served_tenants() -> list[UUID]:
    """The communities this site signs people into, most preferred first.

    TESSERA_TENANT_IDS lists them, comma separated. Without it the site serves only
    TESSERA_TENANT_ID, as before.
    """
    settings = get_settings()
    ids = [part.strip() for part in settings.tenant_ids.split(",") if part.strip()]
    return [UUID(i) for i in ids] if ids else [UUID(settings.tenant_id)]


async def communities_for(conn: AsyncConnection, email: str) -> list[Community]:
    """Served communities that list this email as a member.

    The site serves the communities in its settings, in that order, then every community made
    through sign-up (docs/decisions/0015), oldest first. Any other community is never returned,
    even if the email is in it.
    """
    served = served_tenants()
    cur = await conn.execute(
        "SELECT t.id, t.name, u.is_admin FROM users u JOIN tenants t ON t.id = u.tenant_id "
        "WHERE u.email = %s AND (u.tenant_id = ANY(%s) OR t.self_serve) "
        "ORDER BY t.created_at, t.id",
        (email.lower(), served),
    )
    found = [Community(r["id"], r["name"], r["is_admin"]) for r in await cur.fetchall()]
    listed = {c.tenant_id: c for c in found if c.tenant_id in served}
    return [listed[t] for t in served if t in listed] + [
        c for c in found if c.tenant_id not in listed
    ]
