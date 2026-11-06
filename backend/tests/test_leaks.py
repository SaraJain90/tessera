import pytest
from psycopg import AsyncConnection

from tessera.acl.principals import load_identity, set_scope
from tessera.dev.seed import CORE_TEAM, RAHUL, TENANT, ZOYA
from tessera.retrieval.keyword import keyword_search

from .conftest import requires_db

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
