"""Sign-up: a Google account in no community can create one (docs/decisions/0015)."""

from collections.abc import AsyncIterator

import httpx
import pytest
from psycopg import AsyncConnection

from tessera.api.main import SESSION_COOKIE, SIGNUP_COOKIE

from .conftest import requires_db
from .test_google_signin import (
    FakeGoogle,
    google,  # noqa: F401  (fixture used by name)
    sign_in,
    start_login,
)

pytestmark = requires_db

FOUNDER = "new.founder@gmail.com"


@pytest.fixture(autouse=True)
async def cleanup(admin_conn: AsyncConnection) -> AsyncIterator[None]:
    yield
    await admin_conn.execute(
        "DELETE FROM tenants WHERE created_by_email IN (%s, 'aditi@college.edu')", (FOUNDER,)
    )
    await admin_conn.execute("DELETE FROM signup_tickets")


async def start_signup(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> httpx.Response:
    return await sign_in(client, google, FOUNDER)


async def test_someone_in_no_community_is_sent_to_sign_up_without_a_session(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    r = await start_signup(client, google)
    assert (r.status_code, r.headers["location"]) == (303, "/start")
    assert SIGNUP_COOKIE in r.headers["set-cookie"]
    assert SESSION_COOKIE not in r.headers["set-cookie"]
    assert (await client.get("/search", params={"q": "fest"})).status_code == 401
    assert (await client.get("/auth/signup")).json() == {"email": FOUNDER}


async def test_creating_a_community_makes_you_its_admin_and_signs_you_in(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    await start_signup(client, google)
    r = await client.post("/communities", json={"name": "  Robotics   Club "})
    assert r.status_code == 201

    me = (await client.get("/auth/me")).json()
    assert (me["email"], me["community"], me["is_admin"]) == (FOUNDER, "Robotics Club", True)
    # A brand new community has no documents, and nobody else's leak in.
    assert (await client.get("/search", params={"q": "budget"})).json()["hits"] == []
    overview = (await client.get("/admin/overview")).json()
    [founder] = overview["members"]
    assert founder["email"] == FOUNDER and founder["last_signed_in_at"] is not None


async def test_the_ticket_works_once(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    await start_signup(client, google)
    ticket = client.cookies[SIGNUP_COOKIE]
    assert (await client.post("/communities", json={"name": "First"})).status_code == 201
    client.cookies.clear()
    client.cookies.set(SIGNUP_COOKIE, ticket)
    assert (await client.post("/communities", json={"name": "Second"})).status_code == 401


async def test_a_bad_name_is_refused_and_the_ticket_still_works(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    await start_signup(client, google)
    r = await client.post("/communities", json={"name": " x "})
    assert r.status_code == 422 and "2 to 60" in r.json()["detail"]
    assert (await client.post("/communities", json={"name": "Chess club"})).status_code == 201


async def test_an_expired_ticket_is_refused(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
    admin_conn: AsyncConnection,
) -> None:
    await start_signup(client, google)
    await admin_conn.execute("UPDATE signup_tickets SET expires_at = now() - interval '1 second'")
    assert (await client.get("/auth/signup")).status_code == 401
    assert (await client.post("/communities", json={"name": "Late club"})).status_code == 401


async def test_nobody_creates_a_community_without_signing_in(client: httpx.AsyncClient) -> None:
    client.cookies.clear()
    assert (await client.post("/communities", json={"name": "Ghost club"})).status_code == 401
    client.cookies.set(SIGNUP_COOKIE, "made-up")
    assert (await client.post("/communities", json={"name": "Ghost club"})).status_code == 401


async def test_one_email_creates_at_most_three_communities(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    await start_signup(client, google)
    for name in ("One", "Two", "Three"):
        assert (await client.post("/communities", json={"name": name})).status_code == 201
    r = await client.post("/communities", json={"name": "Four"})
    assert r.status_code == 409 and "3 communities" in r.json()["detail"]


async def test_a_member_can_create_another_community_and_switch_back(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    await sign_in(client, google, "aditi@college.edu")
    assert (
        await client.post("/communities", json={"name": "Aditi's book club"})
    ).status_code == 201

    me = (await client.get("/auth/me")).json()
    assert me["community"] == "Aditi's book club" and me["is_admin"]
    names = [c["name"] for c in me["communities"]]
    assert names[0] == "Dev college club" and "Aditi's book club" in names

    first = me["communities"][0]["tenant_id"]
    assert (await client.post("/auth/switch", json={"tenant_id": first})).status_code == 204
    assert (await client.get("/auth/me")).json()["community"] == "Dev college club"


async def test_the_api_role_cannot_read_tickets(app_conn: AsyncConnection) -> None:
    with pytest.raises(Exception, match="permission denied"):
        await app_conn.execute("SELECT * FROM signup_tickets")


async def test_the_sign_up_button_takes_a_member_to_create_a_community(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    r = await sign_in(client, google, "aditi@college.edu", signup=True)
    assert (r.status_code, r.headers["location"]) == (303, "/start")
    # Signed in as usual, so /start offers to create another community.
    assert (await client.get("/auth/me")).json()["community"] == "Dev college club"


async def test_the_sign_up_button_takes_a_newcomer_to_create_a_community(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    r = await sign_in(client, google, FOUNDER, signup=True)
    assert r.headers["location"] == "/start"
    assert (await client.get("/auth/signup")).json() == {"email": FOUNDER}


async def test_a_plain_sign_in_after_sign_up_was_abandoned_goes_home(
    client: httpx.AsyncClient,
    google: FakeGoogle,  # noqa: F811
) -> None:
    await start_login(client, google, signup=True)
    r = await sign_in(client, google, "aditi@college.edu")
    assert r.headers["location"] == "/"
