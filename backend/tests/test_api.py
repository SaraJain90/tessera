from collections.abc import AsyncIterator

import httpx
import pytest

from tessera.api.main import app, lifespan
from tessera.config import get_settings

from .conftest import requires_db
from .test_index import FakeEmbedder

pytestmark = requires_db


@pytest.fixture
async def client(seeded: None, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.setenv("TESSERA_DEV_AUTH", "true")
    # The real model is 559 MB. Seeded chunks match by keyword, which hybrid search keeps.
    monkeypatch.setattr("tessera.api.main.Embedder", FakeEmbedder)
    get_settings.cache_clear()
    async with lifespan(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    get_settings.cache_clear()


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


async def test_guest_cannot_see_sponsor_contract(client: httpx.AsyncClient) -> None:
    assert await titles_for(client, "zoya.guest@gmail.com", "sponsor payment") == []


async def test_owner_sees_sponsor_contract(client: httpx.AsyncClient) -> None:
    titles = await titles_for(client, "aditi@college.edu", "sponsor payment")
    assert titles == ["Sponsor contracts 2026"]


async def test_domain_member_sees_domain_doc(client: httpx.AsyncClient) -> None:
    assert await titles_for(client, "rahul@college.edu", "shifts") == ["Volunteer schedule"]


async def test_guest_with_unverified_domain_misses_domain_doc(client: httpx.AsyncClient) -> None:
    assert await titles_for(client, "zoya.guest@gmail.com", "shifts") == []
