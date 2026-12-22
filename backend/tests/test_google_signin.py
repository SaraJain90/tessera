from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from psycopg import AsyncConnection

from tessera.api.main import LOGIN_COOKIE, SESSION_COOKIE, app
from tessera.auth.google_signin import TOKEN_URL, code_challenge
from tessera.auth.id_token import CERTS_URL, GoogleKeys
from tessera.config import get_settings

from .conftest import requires_db
from .test_id_token import CLIENT_ID, id_token, jwks

pytestmark = requires_db


class FakeGoogle:
    """Google's certs and token endpoints. Issues an ID token only for the right PKCE verifier."""

    def __init__(self) -> None:
        self.challenge = ""
        self.claims: dict[str, Any] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == CERTS_URL:
            return httpx.Response(200, json=jwks("k1"))
        assert str(request.url) == TOKEN_URL
        form = parse_qs(request.content.decode())
        if code_challenge(form["code_verifier"][0]) != self.challenge:
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(200, json={"id_token": id_token(**self.claims)})


@pytest.fixture
async def google(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[FakeGoogle]:
    monkeypatch.setenv("TESSERA_SIGNIN_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("TESSERA_SIGNIN_CLIENT_SECRET", "test-secret")
    get_settings.cache_clear()
    fake = FakeGoogle()
    real_http = app.state.http
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
        app.state.http = http
        app.state.google_keys = GoogleKeys(http)
        yield fake
    app.state.http = real_http


async def start_login(
    client: httpx.AsyncClient, google: FakeGoogle, *, signup: bool = False
) -> dict[str, str]:
    r = await client.get("/auth/google/login", params={"signup": "true"} if signup else {})
    assert r.status_code == 307
    params = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
    google.challenge = params["code_challenge"]
    return params


async def sign_in(
    client: httpx.AsyncClient,
    google: FakeGoogle,
    email: str,
    *,
    signup: bool = False,
    **claims: Any,
) -> httpx.Response:
    params = await start_login(client, google, signup=signup)
    google.claims = {"email": email, "nonce": params["nonce"], **claims}
    return await client.get(
        "/auth/google/callback", params={"code": "one-time", "state": params["state"]}
    )


async def session_count(admin_conn: AsyncConnection) -> int:
    cur = await admin_conn.execute("SELECT count(*) AS n FROM sessions")
    return (await cur.fetchone())["n"]


async def test_google_sign_in_gives_a_working_session(
    client: httpx.AsyncClient,
    google: FakeGoogle,
) -> None:
    r = await sign_in(client, google, "aditi@college.edu")
    assert (r.status_code, r.headers["location"]) == (303, "/")
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie

    r = await client.get("/search", params={"q": "sponsor payment"})
    assert [h["title"] for h in r.json()["hits"]] == ["Sponsor contracts 2026"]


async def test_login_cookie_is_httponly(
    client: httpx.AsyncClient,
    google: FakeGoogle,
) -> None:
    r = await client.get("/auth/google/login")
    assert LOGIN_COOKIE in r.headers["set-cookie"]
    assert "httponly" in r.headers["set-cookie"].lower()


async def test_hosted_domain_from_google_grants_domain_docs(
    client: httpx.AsyncClient,
    google: FakeGoogle,
) -> None:
    await sign_in(client, google, "rahul@college.edu", hd="college.edu")
    r = await client.get("/search", params={"q": "shifts"})
    assert [h["title"] for h in r.json()["hits"]] == ["Volunteer schedule"]


@pytest.mark.parametrize(
    ("email", "claims", "status"),
    [
        pytest.param("aditi@college.edu", {"nonce": "replayed"}, 401, id="wrong-nonce"),
        pytest.param("aditi@college.edu", {"email_verified": False}, 401, id="unverified"),
        pytest.param("aditi@college.edu", {"aud": "other-app"}, 401, id="wrong-audience"),
    ],
)
async def test_rejected_sign_in_creates_no_session(
    client: httpx.AsyncClient,
    google: FakeGoogle,
    admin_conn: AsyncConnection,
    email: str,
    claims: dict[str, Any],
    status: int,
) -> None:
    before = await session_count(admin_conn)
    r = await sign_in(client, google, email, **claims)
    assert r.status_code == status
    assert SESSION_COOKIE not in r.headers.get("set-cookie", "")
    assert await session_count(admin_conn) == before


async def test_callback_with_another_state_is_rejected(
    client: httpx.AsyncClient,
    google: FakeGoogle,
) -> None:
    params = await start_login(client, google)
    google.claims = {"nonce": params["nonce"]}
    r = await client.get("/auth/google/callback", params={"code": "c", "state": "attackers"})
    assert r.status_code == 400


async def test_callback_without_login_cookie_is_rejected(
    client: httpx.AsyncClient,
    google: FakeGoogle,
) -> None:
    params = await start_login(client, google)
    client.cookies.clear()
    r = await client.get("/auth/google/callback", params={"code": "c", "state": params["state"]})
    assert r.status_code == 400


async def test_stolen_code_without_the_verifier_is_rejected(
    client: httpx.AsyncClient,
    google: FakeGoogle,
) -> None:
    params = await start_login(client, google)
    google.claims = {"nonce": params["nonce"]}
    # The attacker has the code and state from the redirect, but not the verifier, which never
    # left the victim's browser.
    client.cookies.set(LOGIN_COOKIE, f"{params['state']}.{params['nonce']}.guessed-verifier")
    r = await client.get("/auth/google/callback", params={"code": "c", "state": params["state"]})
    assert r.status_code == 401


async def signed_in_at(admin_conn: AsyncConnection, email: str) -> object:
    cur = await admin_conn.execute(
        "SELECT last_signed_in_at FROM users WHERE email = %s AND tenant_id = %s",
        (email, "00000000-0000-0000-0000-000000000001"),
    )
    return (await cur.fetchone())["last_signed_in_at"]


async def test_first_google_sign_in_turns_an_invite_into_a_member(
    client: httpx.AsyncClient, google: FakeGoogle, admin_conn: AsyncConnection
) -> None:
    invited = "new.invite@college.edu"
    await admin_conn.execute(
        "INSERT INTO users (tenant_id, email) VALUES (%s, %s)",
        ("00000000-0000-0000-0000-000000000001", invited),
    )
    try:
        assert await signed_in_at(admin_conn, invited) is None
        await sign_in(client, google, invited)
        assert await signed_in_at(admin_conn, invited) is not None
    finally:
        await admin_conn.execute("DELETE FROM users WHERE email = %s", (invited,))


async def test_the_api_role_can_record_sign_ins_and_nothing_else_about_users(
    app_conn: AsyncConnection,
) -> None:
    from psycopg import errors

    with pytest.raises(errors.InsufficientPrivilege):
        await app_conn.execute("UPDATE users SET is_admin = true")
