"""Community admin actions (docs/decisions/0012).

Each call goes through a SECURITY DEFINER function in infra/migrations/005_admin.sql, which checks
again inside the database that the scoped caller is an admin of the scoped tenant. Call these only
after acl.principals.set_scope, in the same transaction.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from psycopg import AsyncConnection, errors


class NotAdmin(Exception):
    pass


class BadRequest(Exception):
    pass


class NotFound(Exception):
    pass


class Refused(Exception):
    pass


@dataclass(frozen=True)
class SourceStats:
    source: str
    documents: int
    chunks: int
    last_synced: datetime | None


@dataclass(frozen=True)
class Group:
    group_id: UUID
    name: str
    source: str


@dataclass(frozen=True)
class Member:
    user_id: UUID
    email: str
    is_admin: bool
    group_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class Overview:
    sources: list[SourceStats]
    groups: list[Group]
    members: list[Member]


async def _call(conn: AsyncConnection, sql: str, params: tuple = ()) -> list[dict]:
    try:
        cur = await conn.execute(sql, params)
        return await cur.fetchall() if cur.description else []
    except errors.InsufficientPrivilege as e:
        raise NotAdmin from e
    except errors.InvalidParameterValue as e:
        raise BadRequest(e.diag.message_primary) from e
    except errors.NoDataFound as e:
        raise NotFound from e
    except errors.CheckViolation as e:
        raise Refused(e.diag.message_primary) from e


async def overview(conn: AsyncConnection) -> Overview:
    sources = await _call(conn, "SELECT * FROM tessera_admin_sources()")
    groups = await _call(conn, "SELECT * FROM tessera_admin_groups()")
    members = await _call(conn, "SELECT * FROM tessera_admin_members()")
    return Overview(
        sources=[SourceStats(**r) for r in sources],
        groups=[Group(**r) for r in groups],
        members=[Member(**{**r, "group_ids": tuple(r["group_ids"])}) for r in members],
    )


async def set_member(conn: AsyncConnection, email: str, group_ids: list[UUID]) -> UUID:
    [row] = await _call(
        conn, "SELECT tessera_admin_set_member(%s, %s) AS id", (email.strip(), group_ids)
    )
    return row["id"]


async def remove_member(conn: AsyncConnection, user_id: UUID) -> None:
    await _call(conn, "SELECT tessera_admin_remove_member(%s)", (user_id,))
