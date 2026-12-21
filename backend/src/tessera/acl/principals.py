from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection

ANYONE = "anyone"


@dataclass(frozen=True)
class UserIdentity:
    user_id: UUID
    tenant_id: UUID
    email: str
    group_ids: tuple[UUID, ...] = ()
    verified_domain: str | None = None
    # Decides what the site shows. The database checks it again on every admin action.
    is_admin: bool = False


def user_principal(user_id: UUID) -> str:
    return f"user:{user_id}"


def group_principal(group_id: UUID) -> str:
    return f"group:{group_id}"


def domain_principal(domain: str) -> str:
    return f"domain:{domain.lower()}"


def verified_domain(signed_in_domain: str | None, tenant_domains: list[str]) -> str | None:
    """The sign-in domain, only if the tenant has verified it (docs/decisions/0005)."""
    if not signed_in_domain:
        return None
    domain = signed_in_domain.lower()
    return domain if domain in {d.lower() for d in tenant_domains} else None


def principals_for(identity: UserIdentity) -> list[str]:
    # Sorted so the same user always produces the same scope string in logs and query plans.
    found = {ANYONE, user_principal(identity.user_id)}
    found.update(group_principal(g) for g in identity.group_ids)
    if identity.verified_domain:
        found.add(domain_principal(identity.verified_domain))
    return sorted(found)


async def load_identity(
    conn: AsyncConnection,
    tenant_id: UUID,
    email: str,
    signed_in_domain: str | None = None,
) -> UserIdentity | None:
    """`signed_in_domain` must come from a verified sign-in (Google's `hd` claim), never the
    email."""
    # Emails are stored lowercase. Matching lower() on both sides could return two users
    # that differ only by case.
    cur = await conn.execute(
        """
        SELECT u.id, u.tenant_id, u.email, u.is_admin, t.domains,
               coalesce(array_agg(gm.group_id) FILTER (WHERE gm.group_id IS NOT NULL), '{}')
                   AS group_ids
        FROM users u
        JOIN tenants t ON t.id = u.tenant_id
        LEFT JOIN group_members gm ON gm.user_id = u.id
        WHERE u.tenant_id = %s AND u.email = %s
        GROUP BY u.id, t.domains
        """,
        (tenant_id, email.lower()),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return UserIdentity(
        user_id=row["id"],
        tenant_id=row["tenant_id"],
        email=row["email"],
        group_ids=tuple(row["group_ids"]),
        verified_domain=verified_domain(signed_in_domain, row["domains"]),
        is_admin=row["is_admin"],
    )


async def set_scope(conn: AsyncConnection, identity: UserIdentity) -> list[str]:
    """Scope the current transaction for Row Level Security (docs/decisions/0004)."""
    principals = principals_for(identity)
    # is_local=true: the settings vanish at commit, so a pooled connection can't carry this
    # user's scope into the next request.
    await conn.execute(
        "SELECT set_config('tessera.tenant_id', %s, true),"
        "       set_config('tessera.principals', %s::text[]::text, true)",
        (str(identity.tenant_id), principals),
    )
    return principals
