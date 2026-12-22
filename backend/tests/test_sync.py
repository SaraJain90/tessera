"""Server-side sync (docs/decisions/0013): saved logins, outcomes the admin can read, scheduling."""

from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from psycopg import AsyncConnection
from pydantic import SecretStr

from tessera import admin
from tessera.api.main import SESSION_COOKIE
from tessera.auth.sessions import create_session
from tessera.config import Settings
from tessera.connectors.secrets import SecretStore, SecretsUnavailable
from tessera.dev.seed import ADITI, RAHUL, TENANT
from tessera.worker import sync

from .conftest import FakeEmbedder, requires_db
from .test_admin import aditi_is_admin, scoped  # noqa: F401  (fixture used by name)
from .test_index import FakeDrive, doc

pytestmark = requires_db

KEY = SecretStr(Fernet.generate_key().decode())


def store(conn: AsyncConnection, tenant: UUID, key: SecretStr = KEY) -> SecretStore:
    return SecretStore(conn, tenant, key)


async def cursor(conn: AsyncConnection, tenant: UUID, source: str = "google") -> dict | None:
    cur = await conn.execute(
        "SELECT last_success_at, last_attempt_at, last_error, notice FROM sync_cursors "
        "WHERE tenant_id = %s AND source = %s",
        (tenant, source),
    )
    return await cur.fetchone()


def connects_to(*docs, notices: list[str] | None = None) -> sync.Connect:
    async def connect() -> sync.Prepared:
        return sync.Prepared(FakeDrive(list(docs)), notices or [])

    return connect


def fails_with(error: Exception) -> sync.Connect:
    async def connect() -> sync.Prepared:
        raise error

    return connect


# Saved logins


async def test_a_saved_login_round_trips_and_is_not_stored_in_plain_text(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await store(admin_conn, tenant_id).put("google_refresh_token", "1//secret-refresh")
    assert await store(admin_conn, tenant_id).get("google_refresh_token") == "1//secret-refresh"
    cur = await admin_conn.execute(
        "SELECT value FROM connector_secrets WHERE tenant_id = %s", (tenant_id,)
    )
    assert b"secret-refresh" not in bytes((await cur.fetchone())["value"])


async def test_another_key_cannot_read_a_saved_login(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await store(admin_conn, tenant_id).put("google_refresh_token", "1//secret")
    other = SecretStr(Fernet.generate_key().decode())
    with pytest.raises(SecretsUnavailable):
        await store(admin_conn, tenant_id, other).get("google_refresh_token")


async def test_the_environment_login_is_imported_once_then_ignored(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    saved = store(admin_conn, tenant_id)
    assert await saved.get_or_import("notion_install_refresh_token", "from-env") == "from-env"
    # Rotation replaced it, so the old environment value must never come back.
    await saved.put("notion_install_refresh_token", "rotated")
    assert await saved.get_or_import("notion_install_refresh_token", "from-env") == "rotated"


async def test_without_a_key_nothing_is_read(admin_conn: AsyncConnection, tenant_id: UUID) -> None:
    with pytest.raises(SecretsUnavailable):
        SecretStore(admin_conn, tenant_id, None)


async def test_the_api_role_cannot_read_saved_logins(app_conn: AsyncConnection) -> None:
    from psycopg import errors

    with pytest.raises(errors.InsufficientPrivilege):
        await app_conn.execute("SELECT value FROM connector_secrets")


# One sync


async def test_a_successful_sync_records_success_and_its_notices(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    ok = await sync.sync_source(
        admin_conn,
        tenant_id,
        "google",
        connects_to(doc("a"), notices=["rehaan's login expired."]),
        FakeEmbedder(),
    )
    state = await cursor(admin_conn, tenant_id)
    assert ok and state["last_success_at"] is not None and state["last_error"] is None
    assert state["notice"] == "rehaan's login expired."


async def test_an_expired_login_is_reported_in_words_without_the_raw_error(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    expired = httpx.HTTPStatusError(
        "400 invalid_grant refresh_token=1//leaky",
        request=httpx.Request("POST", "https://oauth2.googleapis.com/token"),
        response=httpx.Response(400),
    )
    ok = await sync.sync_source(
        admin_conn, tenant_id, "google", fails_with(expired), FakeEmbedder()
    )
    state = await cursor(admin_conn, tenant_id)
    assert not ok and state["last_success_at"] is None
    assert state["last_error"] == (
        "The Google Drive login expired or was revoked. It needs to be connected again."
    )
    assert "leaky" not in state["last_error"]


async def test_a_failed_sync_keeps_what_the_last_one_saved(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await sync.sync_source(admin_conn, tenant_id, "google", connects_to(doc("a")), FakeEmbedder())
    await sync.sync_source(
        admin_conn, tenant_id, "google", fails_with(RuntimeError("boom")), FakeEmbedder()
    )
    cur = await admin_conn.execute(
        "SELECT count(*) AS n FROM documents WHERE tenant_id = %s AND deleted_at IS NULL",
        (tenant_id,),
    )
    assert (await cur.fetchone())["n"] == 1
    assert (await cursor(admin_conn, tenant_id))["last_error"] == (
        "The Google Drive sync failed. The next sync will try again."
    )


async def test_a_later_success_clears_the_error(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await sync.sync_source(
        admin_conn, tenant_id, "google", fails_with(sync.SyncProblem("x")), FakeEmbedder()
    )
    await sync.sync_source(admin_conn, tenant_id, "google", connects_to(doc("a")), FakeEmbedder())
    assert (await cursor(admin_conn, tenant_id))["last_error"] is None


# Picking the next job


async def request(conn: AsyncConnection, tenant: UUID, source: str = "google") -> int:
    cur = await conn.execute(
        "INSERT INTO sync_requests (tenant_id, source) VALUES (%s, %s) RETURNING id",
        (tenant, source),
    )
    return (await cur.fetchone())["id"]


async def test_a_request_goes_before_the_schedule(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    rid = await request(admin_conn, tenant_id, "notion")
    job = await sync.next_job(admin_conn, tenant_id, ["google"], timedelta(hours=1))
    assert job == sync.SyncJob(tenant_id, "notion", rid)
    # Claimed: a second worker doesn't get it too.
    second = await sync.next_job(admin_conn, None, [], timedelta(hours=1))
    assert second is None


async def test_a_request_whose_worker_died_is_picked_up_again(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    rid = await request(admin_conn, tenant_id)
    await admin_conn.execute(
        "UPDATE sync_requests SET started_at = now() - interval '3 hours' WHERE id = %s", (rid,)
    )
    job = await sync.next_job(admin_conn, None, [], timedelta(hours=1))
    assert job is not None and job.request_id == rid


async def test_a_source_is_due_until_it_has_been_tried_recently(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    hour = timedelta(hours=1)
    assert await sync.next_job(admin_conn, tenant_id, ["google"], hour) == sync.SyncJob(
        tenant_id, "google"
    )
    # A failed attempt counts too, so an expired login isn't retried every few seconds.
    await sync.sync_source(
        admin_conn, tenant_id, "google", fails_with(sync.SyncProblem("x")), FakeEmbedder()
    )
    assert await sync.next_job(admin_conn, tenant_id, ["google"], hour) is None
    assert await sync.next_job(admin_conn, tenant_id, ["google"], timedelta(0)) is None


async def test_a_request_for_a_community_without_logins_finishes_with_a_reason(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    rid = await request(admin_conn, tenant_id)
    job = await sync.next_job(admin_conn, None, [], timedelta(hours=1))
    settings = Settings(_env_file=None, sync_tenant_id=None)
    async with httpx.AsyncClient() as client:
        await sync.run_job(admin_conn, job, settings, client, FakeEmbedder())
    assert (
        "isn't connected for this community" in (await cursor(admin_conn, tenant_id))["last_error"]
    )
    cur = await admin_conn.execute("SELECT finished_at FROM sync_requests WHERE id = %s", (rid,))
    assert (await cur.fetchone())["finished_at"] is not None


# "Sync now", through the database's admin check and the API


@pytest.fixture
async def no_requests_left(admin_conn: AsyncConnection) -> AsyncIterator[None]:
    yield
    await admin_conn.execute("DELETE FROM sync_requests WHERE tenant_id = %s", (TENANT,))


async def test_sync_now_is_for_admins_and_queues_once(
    app_conn: AsyncConnection,
    aditi_is_admin: None,  # noqa: F811
) -> None:
    await scoped(app_conn, "rahul@college.edu")
    with pytest.raises(admin.NotAdmin):
        await admin.request_sync(app_conn, "google")
    await app_conn.rollback()

    await scoped(app_conn, "aditi@college.edu")
    assert await admin.request_sync(app_conn, "google") is True
    assert await admin.request_sync(app_conn, "google") is False


async def test_only_drive_and_notion_can_be_synced_from_the_site(
    app_conn: AsyncConnection,
    aditi_is_admin: None,  # noqa: F811
) -> None:
    await scoped(app_conn, "aditi@college.edu")
    with pytest.raises(admin.BadRequest):
        await admin.request_sync(app_conn, "github")


async def test_sync_now_over_the_api_shows_as_pending(
    client: httpx.AsyncClient,
    admin_conn: AsyncConnection,
    aditi_is_admin: None,  # noqa: F811
    no_requests_left: None,
) -> None:
    client.cookies.set(SESSION_COOKIE, await create_session(admin_conn, RAHUL, "college.edu"))
    assert (await client.post("/admin/sources/google/sync")).status_code == 403

    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, await create_session(admin_conn, ADITI, "college.edu"))
    r = await client.post("/admin/sources/google/sync")
    assert (r.status_code, r.json()) == (202, {"queued": True})
    [google] = (await client.get("/admin/overview")).json()["sources"]
    assert google["sync_pending"] is True


async def test_saving_one_member_login_keeps_the_others(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    from tessera.dev.save_login import save

    saved = store(admin_conn, tenant_id)
    await saved.put_members({"aditi@gmail.com": "aditi-rotated", "rehaan@gmail.com": "old"})
    settings = Settings(
        _env_file=None,
        notion_mcp_tokens={"Rehaan@gmail.com": "rehaan-new", "aditi@gmail.com": "aditi-stale"},
    )
    await save(saved, settings, "notion-member", "rehaan@gmail.com")
    assert await saved.get_members({}) == {
        "aditi@gmail.com": "aditi-rotated",
        "rehaan@gmail.com": "rehaan-new",
    }


# Every connected community is scheduled (step C of sign-up, docs/decisions/0016)


async def connected(conn: AsyncConnection, tenant: UUID) -> None:
    await conn.execute(
        "INSERT INTO source_connections (tenant_id, source, account_email) "
        "VALUES (%s, 'google', 'founder@gmail.com')",
        (tenant,),
    )


async def attempted(conn: AsyncConnection, tenant: UUID, ago: str) -> None:
    await conn.execute(
        "INSERT INTO sync_cursors (tenant_id, source, last_attempt_at) "
        "VALUES (%s, 'google', now() - %s::interval)",
        (tenant, ago),
    )


async def test_a_community_that_connected_drive_gets_scheduled_syncs(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    hour = timedelta(hours=1)
    await connected(admin_conn, tenant_id)
    assert await sync.next_job(admin_conn, None, [], hour) == sync.SyncJob(tenant_id, "google")
    await attempted(admin_conn, tenant_id, "5 minutes")
    assert await sync.next_job(admin_conn, None, [], hour) is None


async def test_the_community_that_waited_longest_goes_first(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    other = (
        await (
            await admin_conn.execute(
                "INSERT INTO tenants (name) VALUES ('Waited longer') RETURNING id"
            )
        ).fetchone()
    )["id"]
    try:
        for tenant, ago in ((tenant_id, "2 hours"), (other, "5 hours")):
            await connected(admin_conn, tenant)
            await attempted(admin_conn, tenant, ago)
        job = await sync.next_job(admin_conn, None, [], timedelta(hours=1))
        assert job == sync.SyncJob(other, "google")
    finally:
        await admin_conn.execute("DELETE FROM tenants WHERE id = %s", (other,))


async def test_a_requested_sync_still_goes_before_scheduled_ones(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await connected(admin_conn, tenant_id)
    rid = await request(admin_conn, tenant_id)
    job = await sync.next_job(admin_conn, None, [], timedelta(hours=1))
    assert job.request_id == rid


async def test_a_crawler_notice_after_the_crawl_reaches_the_admin_page(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    class OverLimit(FakeDrive):
        notices = ["This Drive has more than 500 Google Docs."]

    async def connect() -> sync.Prepared:
        return sync.Prepared(OverLimit([]), ["A member's login expired."])

    assert await sync.sync_source(admin_conn, tenant_id, "google", connect, FakeEmbedder())
    notice = (await cursor(admin_conn, tenant_id))["notice"]
    assert notice == "A member's login expired. This Drive has more than 500 Google Docs."
