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
from tessera.connectors.google_drive import GoogleDrive
from tessera.connectors.notion import Notion, refresh_install_token, refresh_member_token
from tessera.connectors.secrets import (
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


async def connect_drive(client: httpx.AsyncClient, store: SecretStore, s: Settings) -> Prepared:
    refresh = await store.get_or_import(
        GOOGLE_REFRESH,
        s.google_refresh_token.get_secret_value() if s.google_refresh_token else None,
    )
    if not (refresh and s.google_client_id and s.google_client_secret):
        raise SyncProblem("Google Drive isn't connected to the server yet.")
    drive = GoogleDrive(
        client, s.google_client_id, s.google_client_secret.get_secret_value(), refresh
    )
    return Prepared(drive)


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
    await conn.execute(
        "UPDATE sync_cursors SET last_error = NULL, notice = %s "
        "WHERE tenant_id = %s AND source = %s",
        (" ".join(prepared.notices) or None, tenant_id, source),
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
    """An admin's request first, then any source whose scheduled sync is due."""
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
    if tenant_id is None or interval <= timedelta(0):
        return None
    for source in sources:
        cur = await conn.execute(
            "SELECT last_attempt_at > now() - %s AS recent FROM sync_cursors "
            "WHERE tenant_id = %s AND source = %s",
            (interval, tenant_id, source),
        )
        row = await cur.fetchone()
        if not (row and row["recent"]):
            return SyncJob(tenant_id, source)
    return None


async def finish(conn: AsyncConnection, job: SyncJob) -> None:
    if job.request_id is not None:
        await conn.execute(
            "UPDATE sync_requests SET finished_at = now() WHERE id = %s", (job.request_id,)
        )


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
        # Logins belong to the one community the server syncs. Anything else has none.
        if job.tenant_id != sync_tenant or job.source not in configured_sources(settings):
            raise SyncProblem(
                f"{SOURCE_NAMES.get(job.source, job.source)} isn't connected to the server for "
                "this community."
            )
        store = SecretStore(conn, job.tenant_id, settings.secrets_key)
        if job.source == "google":
            return await connect_drive(client, store, settings)
        return await connect_notion(client, store, settings)

    try:
        await sync_source(conn, job.tenant_id, job.source, connect, embedder)
    finally:
        await finish(conn, job)
