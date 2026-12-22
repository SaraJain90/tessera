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
    last_attempt: datetime | None
    last_error: str | None
    notice: str | None
    sync_pending: bool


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
    # None means invited: no Google sign-in has proven this email exists and is theirs yet.
    last_signed_in_at: datetime | None


@dataclass(frozen=True)
class AdminDocument:
    doc_id: UUID
    title: str
    url: str | None
    updated_at: datetime | None
    # Who can open it, in words: emails, "Core team (group)", "Anyone at college.edu".
    access: tuple[str, ...]


@dataclass(frozen=True)
class Folder:
    folder_id: str
    # None: chosen earlier, but the last sync could no longer find it.
    name: str | None
    parent_ids: tuple[str, ...]
    chosen: bool


@dataclass(frozen=True)
class Connection:
    source: str
    account_email: str
    connected_at: datetime


@dataclass(frozen=True)
class Overview:
    sources: list[SourceStats]
    groups: list[Group]
    members: list[Member]
    connections: list[Connection]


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
    connections = await _call(conn, "SELECT * FROM tessera_admin_connections()")
    return Overview(
        connections=[Connection(**r) for r in connections],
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


async def documents(conn: AsyncConnection, source: str) -> list[AdminDocument]:
    """Every live document from one source, with who can open it. Titles only, never text."""
    rows = await _call(conn, "SELECT * FROM tessera_admin_documents(%s)", (source,))
    return [AdminDocument(**{**r, "access": tuple(r["access"])}) for r in rows]


async def request_sync(conn: AsyncConnection, source: str) -> bool:
    """Queues a sync for the worker. False when one is already queued or running."""
    [row] = await _call(conn, "SELECT tessera_admin_request_sync(%s) AS queued", (source,))
    return row["queued"]


async def drive_folders(conn: AsyncConnection) -> list[Folder]:
    """Folders from the last Drive sync, and which ones Tessera is limited to."""
    rows = await _call(conn, "SELECT * FROM tessera_admin_drive_folders()")
    return [Folder(**{**r, "parent_ids": tuple(r["parent_ids"])}) for r in rows]


async def set_drive_folders(conn: AsyncConnection, folder_ids: list[str]) -> bool:
    """Limits Drive to these folders (empty: the whole Drive) and queues a sync.

    Returns False when a sync was already queued or running. That sync reads the new choice
    when it starts, or the next one does.
    """
    [row] = await _call(conn, "SELECT tessera_admin_set_drive_folders(%s) AS queued", (folder_ids,))
    return row["queued"]


async def connect_source(
    conn: AsyncConnection, source: str, account_email: str, sealed: bytes
) -> bool:
    """Saves a login locked for the worker (docs/decisions/0016) and queues a sync."""
    [row] = await _call(
        conn,
        "SELECT tessera_admin_connect_source(%s, %s, %s) AS queued",
        (source, account_email, sealed),
    )
    return row["queued"]
