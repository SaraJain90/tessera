from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection

from tessera.acl.principals import ANYONE, domain_principal, group_principal, user_principal
from tessera.connectors.base import Source, SourcePrincipal


@dataclass(frozen=True)
class Directory:
    """A tenant's users and groups by email, loaded once per indexing run."""

    users: dict[str, UUID]
    groups: dict[str, UUID]
    link_shared_visibility: str


async def load_directory(conn: AsyncConnection, tenant_id: UUID, source: Source) -> Directory:
    cur = await conn.execute(
        "SELECT link_shared_visibility FROM tenants WHERE id = %s", (tenant_id,)
    )
    tenant = await cur.fetchone()
    if tenant is None:
        raise LookupError(f"tenant {tenant_id} does not exist")
    cur = await conn.execute("SELECT email, id FROM users WHERE tenant_id = %s", (tenant_id,))
    users = {r["email"]: r["id"] for r in await cur.fetchall()}
    cur = await conn.execute(
        "SELECT lower(external_id) AS email, id FROM groups WHERE tenant_id = %s AND source = %s",
        (tenant_id, source),
    )
    groups = {r["email"]: r["id"] for r in await cur.fetchall()}
    return Directory(users, groups, tenant["link_shared_visibility"])


def doc_principals(acl: tuple[SourcePrincipal, ...], directory: Directory) -> list[str]:
    """Grants to people or groups Tessera doesn't know are dropped, so they fail closed."""
    found: set[str] = set()
    for grant in acl:
        if grant.kind == "user" and grant.value in directory.users:
            found.add(user_principal(directory.users[grant.value]))
        elif grant.kind == "group" and grant.value in directory.groups:
            found.add(group_principal(directory.groups[grant.value]))
        elif grant.kind == "domain":
            # Safe to keep: only a verified sign-in can give a user this principal (0005).
            found.add(domain_principal(grant.value))
        elif grant.kind == "anyone":
            found.add(ANYONE)
        elif grant.kind == "link" and directory.link_shared_visibility == "tenant":
            found.add(ANYONE)
    return sorted(found)
