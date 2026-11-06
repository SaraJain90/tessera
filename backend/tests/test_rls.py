import psycopg
import pytest
from psycopg import AsyncConnection

from tessera.acl.principals import load_identity, principals_for, set_scope
from tessera.dev.seed import TENANT
from tessera.retrieval.keyword import keyword_search

from .conftest import requires_db

pytestmark = requires_db

ADITI = "aditi@college.edu"
RAHUL = "rahul@college.edu"
ZOYA = "zoya.guest@gmail.com"


async def count(conn: AsyncConnection, table: str) -> int:
    cur = await conn.execute(f"SELECT count(*) AS n FROM {table}")
    return (await cur.fetchone())["n"]


async def scope_as(conn: AsyncConnection, email: str) -> None:
    identity = await load_identity(conn, TENANT, email, signed_in_domain=email.split("@")[1])
    assert identity is not None
    await set_scope(conn, identity)


async def test_missing_scope_returns_zero_rows(app_conn: AsyncConnection) -> None:
    for table in ("chunks", "documents", "doc_acl"):
        assert await count(app_conn, table) == 0, table


async def test_raw_select_returns_only_visible_documents(app_conn: AsyncConnection) -> None:
    await scope_as(app_conn, ZOYA)
    cur = await app_conn.execute("SELECT title FROM documents")
    assert {r["title"] for r in await cur.fetchall()} == {"Guest speaker welcome pack", "Fest FAQ"}


async def test_rls_blocks_query_passing_wrong_principals(app_conn: AsyncConnection) -> None:
    aditi = await load_identity(app_conn, TENANT, ADITI, signed_in_domain="college.edu")
    assert aditi is not None
    await scope_as(app_conn, ZOYA)
    hits = await keyword_search(
        app_conn, tenant_id=TENANT, principals=principals_for(aditi), query="Acme"
    )
    assert hits == []


async def test_scope_ends_with_the_transaction(app_conn: AsyncConnection) -> None:
    await scope_as(app_conn, ADITI)
    assert await count(app_conn, "chunks") > 0
    await app_conn.commit()
    assert await count(app_conn, "chunks") == 0


async def test_anyone_acl_rows_stay_inside_their_tenant(app_conn: AsyncConnection) -> None:
    await scope_as(app_conn, ZOYA)
    cur = await app_conn.execute("SELECT DISTINCT tenant_id FROM doc_acl")
    assert [r["tenant_id"] for r in await cur.fetchall()] == [TENANT]


async def test_api_role_cannot_write_index(app_conn: AsyncConnection) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        await app_conn.execute("UPDATE chunks SET principals = '{anyone}'")


async def test_api_role_cannot_read_other_users_queries(app_conn: AsyncConnection) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        await app_conn.execute("SELECT query FROM query_log")


async def test_domain_principal_needs_verified_domain(app_conn: AsyncConnection) -> None:
    zoya = await load_identity(app_conn, TENANT, ZOYA, signed_in_domain="gmail.com")
    rahul = await load_identity(app_conn, TENANT, RAHUL, signed_in_domain="college.edu")
    unverified = await load_identity(app_conn, TENANT, RAHUL)
    assert zoya and rahul and unverified
    assert not any(p.startswith("domain:") for p in principals_for(zoya))
    assert "domain:college.edu" in principals_for(rahul)
    assert not any(p.startswith("domain:") for p in principals_for(unverified))
