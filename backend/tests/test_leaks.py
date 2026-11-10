from dataclasses import replace
from uuid import UUID

import pytest
from psycopg import AsyncConnection

from tessera.acl.principals import load_identity, set_scope
from tessera.connectors.base import SourcePrincipal
from tessera.dev.drive_users import add_users
from tessera.dev.seed import CORE_TEAM, RAHUL, TENANT, ZOYA
from tessera.retrieval.keyword import keyword_search
from tessera.worker.index import full_crawl

from .conftest import requires_db
from .test_index import FakeDrive, FakeEmbedder, doc

pytestmark = requires_db

ADITI_EMAIL = "aditi@college.edu"
RAHUL_EMAIL = "rahul@college.edu"
ZOYA_EMAIL = "zoya.guest@gmail.com"

# A word found only in one document, and who may retrieve it.
VISIBILITY = {
    "Acme": {ADITI_EMAIL},
    "decorations": {ADITI_EMAIL, RAHUL_EMAIL},
    "shifts": {ADITI_EMAIL, RAHUL_EMAIL},
    "Hall": {ADITI_EMAIL, RAHUL_EMAIL, ZOYA_EMAIL},
    "free": {ADITI_EMAIL, RAHUL_EMAIL, ZOYA_EMAIL},
    "draft": set(),
    "Rival": set(),
}


async def search_as(conn: AsyncConnection, email: str, query: str) -> list[str]:
    identity = await load_identity(conn, TENANT, email, signed_in_domain=email.split("@")[1])
    assert identity is not None
    principals = await set_scope(conn, identity)
    hits = await keyword_search(conn, tenant_id=TENANT, principals=principals, query=query)
    return [h.title for h in hits]


@pytest.mark.parametrize("email", [ADITI_EMAIL, RAHUL_EMAIL, ZOYA_EMAIL])
@pytest.mark.parametrize("query", list(VISIBILITY))
async def test_user_retrieves_only_what_they_can_open(
    app_conn: AsyncConnection, email: str, query: str
) -> None:
    titles = await search_as(app_conn, email, query)
    assert bool(titles) == (email in VISIBILITY[query]), f"{email} got {titles}"


async def test_acl_filter_blocks_guest_without_rls(admin_conn: AsyncConnection) -> None:
    # The owner role bypasses RLS, so only ACL_FILTER stands between Zoya and this document.
    hits = await keyword_search(
        admin_conn, tenant_id=TENANT, principals=["anyone", f"user:{ZOYA}"], query="Acme"
    )
    assert hits == []


async def test_leaving_group_revokes_without_touching_chunks(
    app_conn: AsyncConnection, admin_conn: AsyncConnection
) -> None:
    assert await search_as(app_conn, RAHUL_EMAIL, "decorations")
    await admin_conn.execute(
        "DELETE FROM group_members WHERE group_id = %s AND user_id = %s", (CORE_TEAM, RAHUL)
    )
    try:
        assert await search_as(app_conn, RAHUL_EMAIL, "decorations") == []
    finally:
        await admin_conn.execute(
            "INSERT INTO group_members (group_id, user_id) VALUES (%s, %s)", (CORE_TEAM, RAHUL)
        )


async def test_deleted_document_leaves_search(
    app_conn: AsyncConnection, admin_conn: AsyncConnection
) -> None:
    assert await search_as(app_conn, ZOYA_EMAIL, "free")
    await admin_conn.execute(
        "UPDATE documents SET deleted_at = now() WHERE external_id = 'doc-public-faq'"
    )
    try:
        assert await search_as(app_conn, ZOYA_EMAIL, "free") == []
    finally:
        await admin_conn.execute(
            "UPDATE documents SET deleted_at = NULL WHERE external_id = 'doc-public-faq'"
        )


async def test_crawled_docs_follow_drive_sharing(
    app_conn: AsyncConnection, admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add_users(admin_conn, tenant_id, ["aditi@gmail.com", "rahul@gmail.com", "zoya@gmail.com"])
    link_shared = replace(
        doc("faq"), acl=(SourcePrincipal("user", "aditi@gmail.com"), SourcePrincipal("link"))
    )
    drive = FakeDrive(
        [
            doc("contract", "aditi@gmail.com"),
            doc("budget", "aditi@gmail.com", "rahul@gmail.com"),
            doc("welcome", "aditi@gmail.com", "rahul@gmail.com", "zoya@gmail.com"),
            link_shared,
            doc("stranger-only", "friend@gmail.com"),
        ]
    )
    await full_crawl(admin_conn, drive, FakeEmbedder(), tenant_id)

    async def visible_to(email: str) -> list[str]:
        identity = await load_identity(app_conn, tenant_id, email)
        assert identity is not None
        await set_scope(app_conn, identity)
        # No WHERE clause: Row Level Security alone decides what comes back.
        cur = await app_conn.execute("SELECT external_id FROM documents ORDER BY external_id")
        return [r["external_id"] for r in await cur.fetchall()]

    assert await visible_to("aditi@gmail.com") == ["budget", "contract", "faq", "welcome"]
    assert await visible_to("rahul@gmail.com") == ["budget", "welcome"]
    assert await visible_to("zoya@gmail.com") == ["welcome"]


@pytest.mark.parametrize(
    ("email", "expected"),
    [
        ("aditi@gmail.com", ["budget", "contract"]),
        ("rahul@gmail.com", ["budget"]),
        ("zoya@gmail.com", []),
    ],
)
async def test_crawled_chunks_are_searchable_only_by_permitted_users(
    app_conn: AsyncConnection,
    admin_conn: AsyncConnection,
    tenant_id: UUID,
    email: str,
    expected: list[str],
) -> None:
    await add_users(admin_conn, tenant_id, ["aditi@gmail.com", "rahul@gmail.com", "zoya@gmail.com"])
    drive = FakeDrive(
        [doc("contract", "aditi@gmail.com"), doc("budget", "aditi@gmail.com", "rahul@gmail.com")]
    )
    await full_crawl(admin_conn, drive, FakeEmbedder(), tenant_id)

    identity = await load_identity(app_conn, tenant_id, email)
    assert identity is not None
    principals = await set_scope(app_conn, identity)
    hits = await keyword_search(app_conn, tenant_id=tenant_id, principals=principals, query="text")
    assert sorted(h.title for h in hits) == expected
