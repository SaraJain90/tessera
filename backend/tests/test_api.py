import json
from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from psycopg import AsyncConnection

from tessera.answers import stream
from tessera.answers.prompt import NOT_FOUND
from tessera.api.main import SESSION_COOKIE
from tessera.auth.communities import communities_for
from tessera.auth.sessions import create_session
from tessera.config import get_settings
from tessera.dev.seed import ADITI, OTHER_TENANT, RAHUL, TENANT, ZOYA

from .conftest import requires_db

pytestmark = requires_db


async def titles_for(client: httpx.AsyncClient, email: str, query: str) -> list[str]:
    r = await client.get("/search", params={"q": query}, headers={"X-Dev-User": email})
    assert r.status_code == 200
    return [h["title"] for h in r.json()["hits"]]


async def test_health(client: httpx.AsyncClient) -> None:
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_search_without_user_is_rejected(client: httpx.AsyncClient) -> None:
    r = await client.get("/search", params={"q": "fest"})
    assert r.status_code == 401


async def test_unknown_user_is_rejected(client: httpx.AsyncClient) -> None:
    r = await client.get(
        "/search", params={"q": "fest"}, headers={"X-Dev-User": "stranger@college.edu"}
    )
    assert r.status_code == 401


async def test_dev_header_is_ignored_when_dev_auth_is_off(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TESSERA_DEV_AUTH", "false")
    get_settings.cache_clear()
    r = await client.get(
        "/search", params={"q": "fest"}, headers={"X-Dev-User": "aditi@college.edu"}
    )
    assert r.status_code == 401


async def search_titles(client: httpx.AsyncClient, cookie: str, query: str) -> list[str]:
    client.cookies.set(SESSION_COOKIE, cookie)
    r = await client.get("/search", params={"q": query})
    assert r.status_code == 200
    return [h["title"] for h in r.json()["hits"]]


async def test_session_cookie_signs_in(
    client: httpx.AsyncClient, admin_conn: AsyncConnection
) -> None:
    cookie = await create_session(admin_conn, ADITI, "college.edu")
    assert await search_titles(client, cookie, "sponsor payment") == ["Sponsor contracts 2026"]


async def test_guest_session_cannot_see_sponsor_contract(
    client: httpx.AsyncClient, admin_conn: AsyncConnection
) -> None:
    cookie = await create_session(admin_conn, ZOYA, None)
    assert await search_titles(client, cookie, "sponsor payment") == []


async def test_session_without_verified_domain_misses_domain_doc(
    client: httpx.AsyncClient, admin_conn: AsyncConnection
) -> None:
    cookie = await create_session(admin_conn, RAHUL, None)
    assert await search_titles(client, cookie, "shifts") == []


async def test_bad_cookie_is_rejected_even_with_dev_header(client: httpx.AsyncClient) -> None:
    client.cookies.set(SESSION_COOKIE, "made-up")
    r = await client.get(
        "/search", params={"q": "fest"}, headers={"X-Dev-User": "aditi@college.edu"}
    )
    assert r.status_code == 401


async def test_me_names_the_signed_in_user(
    client: httpx.AsyncClient, admin_conn: AsyncConnection
) -> None:
    client.cookies.set(SESSION_COOKIE, await create_session(admin_conn, RAHUL, None))
    r = await client.get("/auth/me")
    assert r.json() == {
        "email": "rahul@college.edu",
        "is_admin": False,
        "community": "Dev college club",
        "communities": [
            {
                "tenant_id": str(TENANT),
                "name": "Dev college club",
                "current": True,
                "is_admin": False,
            }
        ],
    }


async def test_me_without_session_is_rejected(client: httpx.AsyncClient) -> None:
    assert (await client.get("/auth/me")).status_code == 401


async def test_logout_ends_the_session(
    client: httpx.AsyncClient, admin_conn: AsyncConnection
) -> None:
    cookie = await create_session(admin_conn, ADITI, "college.edu")
    client.cookies.set(SESSION_COOKIE, cookie)
    r = await client.post("/auth/logout")
    assert r.status_code == 204
    assert f'{SESSION_COOKIE}=""' in r.headers["set-cookie"]
    # A copy of the cookie kept from before logout must not work either.
    client.cookies.set(SESSION_COOKIE, cookie)
    r = await client.get("/search", params={"q": "fest"})
    assert r.status_code == 401


async def test_guest_cannot_see_sponsor_contract(client: httpx.AsyncClient) -> None:
    assert await titles_for(client, "zoya.guest@gmail.com", "sponsor payment") == []


async def test_owner_sees_sponsor_contract(client: httpx.AsyncClient) -> None:
    titles = await titles_for(client, "aditi@college.edu", "sponsor payment")
    assert titles == ["Sponsor contracts 2026"]


async def test_domain_member_sees_domain_doc(client: httpx.AsyncClient) -> None:
    assert await titles_for(client, "rahul@college.edu", "shifts") == ["Volunteer schedule"]


async def test_guest_with_unverified_domain_misses_domain_doc(client: httpx.AsyncClient) -> None:
    assert await titles_for(client, "zoya.guest@gmail.com", "shifts") == []


@pytest.fixture
def llm_inputs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Everything the endpoint sends the LLM, with a canned reply instead of a Groq call."""
    sent: list[str] = []

    async def fake_stream(
        _client: object, _key: str, _model: str, messages: list[dict[str, str]]
    ) -> AsyncIterator[str]:
        sent.extend(m["content"] for m in messages)
        yield "From the budget [1]."

    monkeypatch.setattr(stream, "stream_chat", fake_stream)
    return sent


async def answer_events(client: httpx.AsyncClient, email: str, query: str) -> list[tuple]:
    r = await client.get("/answer", params={"q": query}, headers={"X-Dev-User": email})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    # Without no-transform, the Next.js proxy gzips the stream and delivers it all at the end.
    assert "no-transform" in r.headers["cache-control"]
    events = []
    for block in r.text.strip().split("\n\n"):
        name, data = block.split("\n")
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


async def test_llm_never_receives_a_document_the_user_cannot_open(
    client: httpx.AsyncClient, llm_inputs: list[str]
) -> None:
    events = await answer_events(client, "rahul@college.edu", "decorations or Acme")
    assert [s["title"] for s in events[0][1]] == ["Fest budget plan"]
    sent = "\n".join(llm_inputs)
    assert "decorations 20,000" in sent
    # Checked against the contract's own text: the question itself says "Acme".
    assert "2.5 lakh" not in sent
    assert "Sponsor contracts 2026" not in sent


async def test_guest_gets_not_found_without_an_llm_call(
    client: httpx.AsyncClient, llm_inputs: list[str]
) -> None:
    events = await answer_events(client, "zoya.guest@gmail.com", "Acme sponsor payment")
    assert events == [("sources", []), ("token", {"text": NOT_FOUND}), ("done", {})]
    assert llm_inputs == []


# Multi-community sign-in (TESSERA_TENANT_IDS): one site, several tenants, one tenant per session.


@pytest.fixture
async def aditi_in_both(
    admin_conn: AsyncConnection, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[None]:
    await admin_conn.execute(
        "INSERT INTO users (tenant_id, email) VALUES (%s, 'aditi@college.edu')", (OTHER_TENANT,)
    )
    monkeypatch.setenv("TESSERA_TENANT_IDS", f"{TENANT},{OTHER_TENANT}")
    get_settings.cache_clear()
    yield
    await admin_conn.execute("DELETE FROM users WHERE tenant_id = %s", (OTHER_TENANT,))
    get_settings.cache_clear()


async def switch(client: httpx.AsyncClient, cookie: str, tenant: UUID) -> httpx.Response:
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, cookie)
    return await client.post("/auth/switch", json={"tenant_id": str(tenant)})


async def test_member_of_two_communities_lists_both_in_served_order(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_in_both: None
) -> None:
    communities = await communities_for(admin_conn, "Aditi@College.edu")
    assert [c.tenant_id for c in communities] == [TENANT, OTHER_TENANT]


async def test_a_community_the_site_does_not_serve_is_never_listed(
    admin_conn: AsyncConnection, aditi_in_both: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TESSERA_TENANT_IDS", str(TENANT))
    get_settings.cache_clear()
    assert [c.tenant_id for c in await communities_for(admin_conn, "aditi@college.edu")] == [TENANT]


async def test_switching_shows_only_the_new_communitys_documents(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_in_both: None
) -> None:
    cookie = await create_session(admin_conn, ADITI, "college.edu")
    assert await search_titles(client, cookie, "rival roadmap") == []

    r = await switch(client, cookie, OTHER_TENANT)
    assert r.status_code == 204
    new_cookie = r.cookies[SESSION_COOKIE]
    assert await search_titles(client, new_cookie, "rival roadmap") == ["Rival plans"]
    # Nothing from the first community comes along, not even what Aditi could open there.
    assert await search_titles(client, new_cookie, "sponsor payment") == []


async def test_switching_ends_the_old_session(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_in_both: None
) -> None:
    cookie = await create_session(admin_conn, ADITI, "college.edu")
    assert (await switch(client, cookie, OTHER_TENANT)).status_code == 204
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, cookie)
    assert (await client.get("/search", params={"q": "fest"})).status_code == 401


async def test_cannot_switch_into_a_community_you_are_not_in(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_in_both: None
) -> None:
    cookie = await create_session(admin_conn, ZOYA, None)
    assert (await switch(client, cookie, OTHER_TENANT)).status_code == 404


async def test_cannot_switch_into_a_community_the_site_does_not_serve(
    client: httpx.AsyncClient,
    admin_conn: AsyncConnection,
    aditi_in_both: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TESSERA_TENANT_IDS", str(TENANT))
    get_settings.cache_clear()
    cookie = await create_session(admin_conn, ADITI, "college.edu")
    assert (await switch(client, cookie, OTHER_TENANT)).status_code == 404


async def test_switching_needs_a_session_not_the_dev_header(client: httpx.AsyncClient) -> None:
    r = await client.post(
        "/auth/switch",
        json={"tenant_id": str(OTHER_TENANT)},
        headers={"X-Dev-User": "aditi@college.edu"},
    )
    assert r.status_code == 401
