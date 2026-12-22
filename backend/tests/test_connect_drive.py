"""Admins connect Google Drive from the site (docs/decisions/0016)."""

import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from psycopg import AsyncConnection
from pydantic import SecretStr

from tessera.api.main import CONNECT_COOKIE, SESSION_COOKIE, app
from tessera.auth.google_signin import DRIVE_READONLY, TOKEN_URL
from tessera.auth.id_token import CERTS_URL, GoogleKeys
from tessera.auth.sessions import create_session
from tessera.config import Settings, get_settings
from tessera.connectors.sealed import CannotOpen, new_key_pair, open_sealed, seal
from tessera.connectors.secrets import GOOGLE_LOGIN, GOOGLE_REFRESH, SecretStore
from tessera.dev.seed import ADITI, RAHUL, TENANT
from tessera.worker import sync

from .conftest import FakeEmbedder, requires_db
from .test_admin import aditi_is_admin  # noqa: F401  (fixture used by name)
from .test_id_token import CLIENT_ID, id_token, jwks

pytestmark = requires_db

PUBLIC, PRIVATE = new_key_pair()
SECRETS_KEY = SecretStr(Fernet.generate_key().decode())
LOGIN = {"client_id": CLIENT_ID, "refresh_token": "1//aditi-drive"}


def worker_settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,
        signin_client_id=CLIENT_ID,
        signin_client_secret=SecretStr("signin-secret"),
        connect_private_key=SecretStr(PRIVATE),
        secrets_key=SECRETS_KEY,
        **overrides,
    )


async def connect(conn: AsyncConnection, tenant: UUID, sealed: bytes) -> None:
    await conn.execute(
        "INSERT INTO source_connections (tenant_id, source, account_email, sealed) "
        "VALUES (%s, 'google', 'aditi@gmail.com', %s) "
        "ON CONFLICT (tenant_id, source) DO UPDATE SET sealed = EXCLUDED.sealed",
        (tenant, sealed),
    )


# Locking logins


def test_a_sealed_login_opens_only_with_the_matching_private_key() -> None:
    sealed = seal(PUBLIC, LOGIN)
    assert open_sealed(PRIVATE, sealed) == LOGIN
    assert b"aditi-drive" not in sealed
    _, other_private = new_key_pair()
    with pytest.raises(CannotOpen):
        open_sealed(other_private, sealed)
    with pytest.raises(CannotOpen):
        open_sealed(None, sealed)


# The worker


async def test_the_worker_adopts_a_new_login_once(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await connect(admin_conn, tenant_id, seal(PUBLIC, LOGIN))
    store = SecretStore(admin_conn, tenant_id, SECRETS_KEY)
    await sync.adopt_new_login(admin_conn, tenant_id, store, worker_settings())
    assert json.loads(await store.get(GOOGLE_LOGIN)) == LOGIN
    cur = await admin_conn.execute(
        "SELECT sealed FROM source_connections WHERE tenant_id = %s", (tenant_id,)
    )
    assert (await cur.fetchone())["sealed"] is None


async def test_a_login_locked_with_another_key_is_a_problem_for_the_operator(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    other_public, _ = new_key_pair()
    await connect(admin_conn, tenant_id, seal(other_public, LOGIN))
    store = SecretStore(admin_conn, tenant_id, SECRETS_KEY)
    with pytest.raises(sync.SyncProblem, match="connect keys"):
        await sync.adopt_new_login(admin_conn, tenant_id, store, worker_settings())


async def test_a_new_community_never_gets_the_servers_own_drive_login(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    settings = worker_settings(
        google_client_id="legacy",
        google_client_secret=SecretStr("s"),
        google_refresh_token=SecretStr("1//udaan-admins-drive"),
    )
    store = SecretStore(admin_conn, tenant_id, SECRETS_KEY)
    async with httpx.AsyncClient() as client:
        with pytest.raises(sync.SyncProblem, match="isn't connected yet"):
            await sync.connect_drive(admin_conn, tenant_id, client, store, settings)
    assert await store.get(GOOGLE_REFRESH) is None


async def test_a_connected_community_syncs_with_its_own_login_and_app(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    refreshed: list[dict[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            refreshed.append(parse_qs(request.content.decode()))
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return httpx.Response(200, json={"files": []})

    await connect(admin_conn, tenant_id, seal(PUBLIC, LOGIN))
    await admin_conn.execute(
        "INSERT INTO sync_requests (tenant_id, source) VALUES (%s, 'google')", (tenant_id,)
    )
    job = await sync.next_job(admin_conn, None, [], sync.timedelta(hours=1))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await sync.run_job(admin_conn, job, worker_settings(), client, FakeEmbedder())

    cur = await admin_conn.execute(
        "SELECT last_success_at, last_error FROM sync_cursors WHERE tenant_id = %s", (tenant_id,)
    )
    row = await cur.fetchone()
    assert row["last_error"] is None and row["last_success_at"] is not None
    assert refreshed[0]["client_id"] == [CLIENT_ID]
    assert refreshed[0]["client_secret"] == ["signin-secret"]
    assert refreshed[0]["refresh_token"] == ["1//aditi-drive"]


def test_a_login_from_an_unknown_google_app_is_refused() -> None:
    with pytest.raises(sync.SyncProblem, match="Google app"):
        sync.client_secret_for("someone-elses-app", worker_settings())


# The site


class FakeGoogleDrive:
    """Google's token endpoint for the connect flow."""

    def __init__(self) -> None:
        self.nonce = ""
        self.scope = f"openid email {DRIVE_READONLY}"

    def handler(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == CERTS_URL:
            return httpx.Response(200, json=jwks("k1"))
        assert str(request.url) == TOKEN_URL
        return httpx.Response(
            200,
            json={
                "id_token": id_token(email="aditi.drive@gmail.com", nonce=self.nonce),
                "refresh_token": "1//aditi-drive",
                "access_token": "a",
                "scope": self.scope,
            },
        )


@pytest.fixture
async def google(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[FakeGoogleDrive]:
    monkeypatch.setenv("TESSERA_SIGNIN_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("TESSERA_SIGNIN_CLIENT_SECRET", "signin-secret")
    monkeypatch.setenv("TESSERA_CONNECT_PUBLIC_KEY", PUBLIC)
    get_settings.cache_clear()
    fake = FakeGoogleDrive()
    real_http = app.state.http
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
        app.state.http = http
        app.state.google_keys = GoogleKeys(http)
        yield fake
    app.state.http = real_http
    get_settings.cache_clear()
    for table in ("source_connections", "sync_requests"):
        await admin_conn.execute(f"DELETE FROM {table} WHERE tenant_id = %s", (TENANT,))


async def as_user(client: httpx.AsyncClient, admin_conn: AsyncConnection, user: UUID) -> None:
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, await create_session(admin_conn, user, "college.edu"))


async def start_connect(client: httpx.AsyncClient, google: FakeGoogleDrive) -> str:
    r = await client.get("/admin/drive/connect")
    assert r.status_code == 307
    params = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
    assert DRIVE_READONLY in params["scope"] and params["access_type"] == "offline"
    google.nonce = params["nonce"]
    return params["state"]


async def outcome(r: httpx.Response) -> str:
    assert r.status_code == 303
    return r.headers["location"]


@pytest.mark.usefixtures("aditi_is_admin")
async def test_admin_connects_drive_and_only_the_worker_can_open_the_login(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, google: FakeGoogleDrive
) -> None:
    await as_user(client, admin_conn, ADITI)
    state = await start_connect(client, google)
    r = await client.get("/admin/drive/callback", params={"code": "c", "state": state})
    assert await outcome(r) == "/admin?drive=connected"

    cur = await admin_conn.execute(
        "SELECT account_email, sealed FROM source_connections WHERE tenant_id = %s", (TENANT,)
    )
    row = await cur.fetchone()
    assert row["account_email"] == "aditi.drive@gmail.com"
    assert open_sealed(PRIVATE, bytes(row["sealed"])) == LOGIN

    overview = (await client.get("/admin/overview")).json()
    assert overview["connections"][0]["account_email"] == "aditi.drive@gmail.com"
    assert any(s["source"] == "google" and s["sync_pending"] for s in overview["sources"])


@pytest.mark.usefixtures("aditi_is_admin")
async def test_unticking_the_drive_box_connects_nothing(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, google: FakeGoogleDrive
) -> None:
    await as_user(client, admin_conn, ADITI)
    state = await start_connect(client, google)
    google.scope = "openid email"
    r = await client.get("/admin/drive/callback", params={"code": "c", "state": state})
    assert await outcome(r) == "/admin?drive=no-drive"
    cur = await admin_conn.execute(
        "SELECT 1 FROM source_connections WHERE tenant_id = %s", (TENANT,)
    )
    assert await cur.fetchone() is None


@pytest.mark.usefixtures("aditi_is_admin")
@pytest.mark.parametrize(
    ("params", "cookie_tenant", "expected"),
    [
        pytest.param({"error": "access_denied"}, None, "cancelled", id="said-no"),
        pytest.param({"code": "c", "state": "attackers"}, None, "expired", id="wrong-state"),
        pytest.param(
            {"code": "c"}, "00000000-0000-0000-0000-000000000002", "expired", id="other-community"
        ),
    ],
)
async def test_a_bad_callback_connects_nothing(
    client: httpx.AsyncClient,
    admin_conn: AsyncConnection,
    google: FakeGoogleDrive,
    params: dict[str, str],
    cookie_tenant: str | None,
    expected: str,
) -> None:
    await as_user(client, admin_conn, ADITI)
    state = await start_connect(client, google)
    if cookie_tenant:
        attempt = client.cookies[CONNECT_COOKIE].partition(".")[2]
        client.cookies.delete(CONNECT_COOKIE)
        client.cookies.set(CONNECT_COOKIE, f"{cookie_tenant}.{attempt}")
        params = {**params, "state": state}
    r = await client.get("/admin/drive/callback", params=params)
    assert await outcome(r) == f"/admin?drive={expected}"
    cur = await admin_conn.execute(
        "SELECT 1 FROM source_connections WHERE tenant_id = %s", (TENANT,)
    )
    assert await cur.fetchone() is None


@pytest.mark.usefixtures("aditi_is_admin")
async def test_members_cannot_connect_drive(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, google: FakeGoogleDrive
) -> None:
    await as_user(client, admin_conn, RAHUL)
    assert (await client.get("/admin/drive/connect")).status_code == 403
    assert (await client.get("/admin/drive/callback", params={"code": "c"})).status_code == 403


@pytest.mark.usefixtures("aditi_is_admin")
async def test_without_the_public_key_the_site_says_connecting_is_unavailable(
    client: httpx.AsyncClient,
    admin_conn: AsyncConnection,
    google: FakeGoogleDrive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TESSERA_CONNECT_PUBLIC_KEY")
    get_settings.cache_clear()
    await as_user(client, admin_conn, ADITI)
    assert await outcome(await client.get("/admin/drive/connect")) == "/admin?drive=unavailable"


async def test_the_api_role_cannot_read_connections(app_conn: AsyncConnection) -> None:
    with pytest.raises(Exception, match="permission denied"):
        await app_conn.execute("SELECT * FROM source_connections")
