"""Server-side sync: full crawls on a schedule and on request (docs/decisions/0013)."""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

import httpx
from psycopg import AsyncConnection

from tessera.config import Settings
from tessera.connectors.base import Crawler
from tessera.connectors.google_drive import DriveFolder, GoogleDrive, folders_within
from tessera.connectors.notion import Notion, refresh_install_token, refresh_member_token
from tessera.connectors.sealed import CannotOpen, open_sealed
from tessera.connectors.secrets import (
    GOOGLE_LOGIN,
    GOOGLE_REFRESH,
    NOTION_INSTALL,
    SecretStore,
    SecretsUnavailable,
)
from tessera.retrieval.embedder import Embedder
from tessera.worker.index import full_crawl

log = logging.getLogger("tessera.sync")

SOURCE_NAMES = {"google": "Google Drive", "notion": "Notion"}
# A request whose worker died mid-sync is picked up again after this long.
STALE_REQUEST = timedelta(hours=2)
# Hosts that answer a refresh with an error when a login has expired or been revoked.
TOKEN_HOSTS = {"oauth2.googleapis.com", "api.notion.com", "mcp.notion.com"}


class SyncProblem(Exception):
    """Something an admin can act on. The message is shown on the admin page."""


@dataclass
class Prepared:
    crawler: Crawler
    # Shown to admins after a successful sync, like a member whose login expired.
    notices: list[str] = field(default_factory=list)


Connect = Callable[[], Awaitable[Prepared]]


async def connect_drive(
    conn: AsyncConnection,
    tenant_id: UUID,
    client: httpx.AsyncClient,
    store: SecretStore,
    s: Settings,
    *,
    env_login: bool = False,
) -> Prepared:
    """A Drive crawler for this community, with its own login.

    env_login: may this community use the login from the server's settings file? Only the one
    community the server was set up for (TESSERA_SYNC_TENANT_ID). Any other community gets only
    a login its own admin connected on the site, so it can never read someone else's Drive.
    """
    await adopt_new_login(conn, tenant_id, store, s)
    saved = await store.get(GOOGLE_LOGIN)
    if saved:
        login = json.loads(saved)
        client_id, refresh = login["client_id"], login["refresh_token"]
        client_secret = client_secret_for(client_id, s)
    else:
        refresh = None
        if env_login:
            refresh = await store.get_or_import(
                GOOGLE_REFRESH,
                s.google_refresh_token.get_secret_value() if s.google_refresh_token else None,
            )
        client_id = s.google_client_id
        client_secret = (
            s.google_client_secret.get_secret_value() if s.google_client_secret else None
        )
    if not (refresh and client_id and client_secret):
        raise SyncProblem("Google Drive isn't connected yet. An admin can connect it here.")
    drive = GoogleDrive(client, client_id, client_secret, refresh)
    drive.limit = s.drive_document_limit
    folders = await drive.list_folders()
    notices = await apply_folder_choice(conn, tenant_id, drive, folders)
    return Prepared(drive, notices)


def client_secret_for(client_id: str, s: Settings) -> str:
    """The secret of the Google app that issued a login. A refresh needs the same app."""
    if client_id == s.signin_client_id and s.signin_client_secret:
        return s.signin_client_secret.get_secret_value()
    if client_id == s.google_client_id and s.google_client_secret:
        return s.google_client_secret.get_secret_value()
    raise SyncProblem(
        "Drive was connected through a Google app this server isn't set up for. "
        "The site operator needs to check the server's settings."
    )


async def adopt_new_login(
    conn: AsyncConnection, tenant_id: UUID, store: SecretStore, s: Settings
) -> None:
    """Moves a login an admin just connected (locked by the API) into the worker's store."""
    cur = await conn.execute(
        "SELECT sealed FROM source_connections "
        "WHERE tenant_id = %s AND source = 'google' AND sealed IS NOT NULL",
        (tenant_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return
    sealed = bytes(row["sealed"])
    try:
        login = open_sealed(
            s.connect_private_key.get_secret_value() if s.connect_private_key else None, sealed
        )
    except CannotOpen as e:
        raise SyncProblem(
            "The new Drive login couldn't be opened. The site operator needs to check the "
            "server's connect keys."
        ) from e
    await store.put(
        GOOGLE_LOGIN,
        json.dumps({"client_id": login["client_id"], "refresh_token": login["refresh_token"]}),
    )
    # Only if nobody connected again meanwhile, so a newer login is never thrown away.
    await conn.execute(
        "UPDATE source_connections SET sealed = NULL "
        "WHERE tenant_id = %s AND source = 'google' AND sealed = %s",
        (tenant_id, sealed),
    )


async def apply_folder_choice(
    conn: AsyncConnection, tenant_id: UUID, drive: GoogleDrive, folders: list[DriveFolder]
) -> list[str]:
    """Saves the folder list for the admin page and limits the crawl to the admin's choice.

    Returns notices for chosen folders the account can no longer see. Their docs drop out of the
    index on this sync, which is what the admin would expect from a folder that is gone.
    """
    async with conn.transaction():
        await conn.execute("DELETE FROM drive_folders WHERE tenant_id = %s", (tenant_id,))
        async with conn.cursor() as cur:
            await cur.executemany(
                "INSERT INTO drive_folders (tenant_id, folder_id, name, parent_ids) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                [(tenant_id, f.folder_id, f.name, list(f.parent_ids)) for f in folders],
            )
    cur = await conn.execute(
        "SELECT folder_id FROM source_folders WHERE tenant_id = %s AND source = 'google'",
        (tenant_id,),
    )
    chosen = {r["folder_id"] for r in await cur.fetchall()}
    if not chosen:
        drive.only_in = None
        return []
    tree = {f.folder_id: f.parent_ids for f in folders}
    drive.only_in = folders_within(chosen & tree.keys(), tree)
    missing = len(chosen - tree.keys())
    if not missing:
        return []
    return [
        f"{missing} chosen Drive folder{'s' if missing > 1 else ''} can no longer be found, so "
        "nothing is read from "
        f"{'them' if missing > 1 else 'it'}. It may have been deleted or unshared."
    ]


async def connect_notion(client: httpx.AsyncClient, store: SecretStore, s: Settings) -> Prepared:
    install = await store.get_or_import(
        NOTION_INSTALL,
        s.notion_refresh_token.get_secret_value() if s.notion_refresh_token else None,
    )
    members = await store.get_members(s.notion_mcp_tokens)
    if not (install and s.notion_client_id and s.notion_client_secret and s.notion_mcp_client):
        raise SyncProblem("Notion isn't connected to the server yet.")

    access, rotated = await refresh_install_token(
        client, s.notion_client_id, s.notion_client_secret.get_secret_value(), install
    )
    # Notion already invalidated the old token, so this must be saved before anything can fail.
    await store.put(NOTION_INSTALL, rotated)

    client_id = json.loads(s.notion_mcp_client)["client_id"]
    fresh: dict[str, str] = {}
    expired: list[str] = []
    for email in sorted(members):
        try:
            member_access, member_rotated = await refresh_member_token(
                client, client_id, members[email]
            )
        except httpx.HTTPStatusError:
            expired.append(email)
            continue
        members[email] = member_rotated
        await store.put_members(members)
        fresh[email] = member_access
    notices = [
        f"{email}'s Notion login expired, so they get no Notion pages until they reconnect."
        for email in expired
    ]
    return Prepared(Notion(client, access, fresh), notices)


def problem_text(source: str, error: Exception) -> str:
    """What the admin page says when a sync fails. Never the raw error: it may hold tokens."""
    name = SOURCE_NAMES.get(source, source)
    if isinstance(error, SyncProblem):
        return str(error)
    if isinstance(error, SecretsUnavailable):
        return "The server can't read its saved logins. The site operator needs to check them."
    if isinstance(error, httpx.HTTPStatusError) and error.request.url.host in TOKEN_HOSTS:
        return f"The {name} login expired or was revoked. It needs to be connected again."
    if isinstance(error, httpx.TransportError):
        return f"Couldn't reach {name}. The next sync will try again."
    return f"The {name} sync failed. The next sync will try again."


async def sync_source(
    conn: AsyncConnection,
    tenant_id: UUID,
    source: str,
    connect: Connect,
    embedder: Embedder,
) -> bool:
    """One full crawl, with its outcome saved for the admin page. True when it succeeded.

    A failure part way keeps what was already saved and deletes nothing (full_crawl only marks
    missing documents after a complete crawl), so the index never loses access it had.
    """
    await conn.execute(
        "INSERT INTO sync_cursors (tenant_id, source, last_attempt_at) VALUES (%s, %s, now()) "
        "ON CONFLICT (tenant_id, source) DO UPDATE SET last_attempt_at = now()",
        (tenant_id, source),
    )
    try:
        prepared = await connect()
        saved, removed = await full_crawl(conn, prepared.crawler, embedder, tenant_id)
    except Exception as e:
        log.exception("sync of %s for %s failed", source, tenant_id)
        await conn.execute(
            "UPDATE sync_cursors SET last_error = %s WHERE tenant_id = %s AND source = %s",
            (problem_text(source, e), tenant_id, source),
        )
        return False
    # Some crawlers only know what to say once they finished, like a Drive over its limit.
    notices = prepared.notices + list(getattr(prepared.crawler, "notices", []))
    await conn.execute(
        "UPDATE sync_cursors SET last_error = NULL, notice = %s "
        "WHERE tenant_id = %s AND source = %s",
        (" ".join(notices) or None, tenant_id, source),
    )
    log.info("synced %s for %s: saved %d, marked %d deleted", source, tenant_id, saved, removed)
    return True


@dataclass(frozen=True)
class SyncJob:
    tenant_id: UUID
    source: str
    # The "Sync now" request this job answers, if any.
    request_id: int | None = None


async def next_job(
    conn: AsyncConnection, tenant_id: UUID | None, sources: list[str], interval: timedelta
) -> SyncJob | None:
    """An admin's request first, then the scheduled sync that has waited longest."""
    cur = await conn.execute(
        """
        UPDATE sync_requests SET started_at = now()
        WHERE id = (
            SELECT id FROM sync_requests
            WHERE finished_at IS NULL AND (started_at IS NULL OR started_at < now() - %s)
            ORDER BY requested_at
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        )
        RETURNING id, tenant_id, source
        """,
        (STALE_REQUEST,),
    )
    row = await cur.fetchone()
    if row:
        return SyncJob(row["tenant_id"], row["source"], row["id"])
    if interval <= timedelta(0):
        return None
    # Due: the server's own community's sources, and every community that connected Drive on
    # the site. The one that has waited longest goes first, so no community starves.
    cur = await conn.execute(
        """
        WITH candidates AS (
            SELECT %(tenant)s::uuid AS tenant_id, source
            FROM unnest(%(sources)s::text[]) AS source
            WHERE %(tenant)s::uuid IS NOT NULL
            UNION
            SELECT tenant_id, source FROM source_connections
        )
        SELECT c.tenant_id, c.source FROM candidates c
        LEFT JOIN sync_cursors s ON s.tenant_id = c.tenant_id AND s.source = c.source
        WHERE s.last_attempt_at IS NULL OR s.last_attempt_at <= now() - %(interval)s
        ORDER BY s.last_attempt_at NULLS FIRST, c.tenant_id, c.source
        LIMIT 1
        """,
        {"tenant": tenant_id, "sources": sources, "interval": interval},
    )
    row = await cur.fetchone()
    return SyncJob(row["tenant_id"], row["source"]) if row else None


async def finish(conn: AsyncConnection, job: SyncJob) -> None:
    if job.request_id is not None:
        await conn.execute(
            "UPDATE sync_requests SET finished_at = now() WHERE id = %s", (job.request_id,)
        )


async def has_connection(conn: AsyncConnection, tenant_id: UUID) -> bool:
    cur = await conn.execute(
        "SELECT 1 FROM source_connections WHERE tenant_id = %s AND source = 'google'", (tenant_id,)
    )
    return await cur.fetchone() is not None


def configured_sources(s: Settings) -> list[str]:
    """Sources this server has the app settings for. Their logins may still be missing."""
    found = []
    if s.google_client_id and s.google_client_secret:
        found.append("google")
    if s.notion_client_id and s.notion_client_secret and s.notion_mcp_client:
        found.append("notion")
    return found


async def run_job(
    conn: AsyncConnection,
    job: SyncJob,
    settings: Settings,
    client: httpx.AsyncClient,
    embedder: Embedder,
) -> None:
    sync_tenant = UUID(settings.sync_tenant_id) if settings.sync_tenant_id else None

    async def connect() -> Prepared:
        # The server's own logins belong to the one community it was set up for. Any other
        # community syncs Drive only once its admin connected Drive on the site.
        set_up_here = job.tenant_id == sync_tenant and job.source in configured_sources(settings)
        connected = job.source == "google" and await has_connection(conn, job.tenant_id)
        if not (set_up_here or connected):
            raise SyncProblem(
                f"{SOURCE_NAMES.get(job.source, job.source)} isn't connected for this "
                "community yet."
            )
        store = SecretStore(conn, job.tenant_id, settings.secrets_key)
        if job.source == "google":
            return await connect_drive(
                conn, job.tenant_id, client, store, settings, env_login=job.tenant_id == sync_tenant
            )
        return await connect_notion(client, store, settings)

    try:
        await sync_source(conn, job.tenant_id, job.source, connect, embedder)
    finally:
        await finish(conn, job)
