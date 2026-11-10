from dataclasses import replace
from uuid import UUID

import pytest
from psycopg import AsyncConnection

from tessera.acl.principals import load_identity, set_scope
from tessera.connectors.base import SourcePrincipal
from tessera.dev.drive_users import add_users
from tessera.dev.seed import CORE_TEAM, RAHUL, TENANT, ZOYA
from tessera.retrieval.embedder import DIMENSIONS
from tessera.retrieval.keyword import keyword_search
from tessera.retrieval.vector import vector_search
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


def axis(i: int, nudge: int | None = None) -> list[float]:
    vector = [0.0] * DIMENSIONS
    vector[i] = 1.0
    if nudge is not None:
        vector[nudge] = 0.01
    return vector


class AxisEmbedder:
    """Gives each fake doc a chosen vector, so which doc is nearest is known in advance."""

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.vectors[t.removeprefix("text of ")] for t in texts]


async def vector_search_as(
    conn: AsyncConnection, tenant_id: UUID, email: str, query: list[float]
) -> list[str]:
    identity = await load_identity(conn, tenant_id, email)
    assert identity is not None
    principals = await set_scope(conn, identity)
    hits = await vector_search(conn, tenant_id=tenant_id, principals=principals, embedding=query)
    return [h.title for h in hits]


@pytest.mark.parametrize(
    ("email", "expected"),
    [
        ("aditi@gmail.com", ["contract", "budget", "welcome"]),
        ("rahul@gmail.com", ["budget", "welcome"]),
        ("zoya@gmail.com", ["welcome"]),
    ],
)
async def test_vector_search_skips_nearer_chunks_the_user_cannot_open(
    app_conn: AsyncConnection,
    admin_conn: AsyncConnection,
    tenant_id: UUID,
    email: str,
    expected: list[str],
) -> None:
    await add_users(admin_conn, tenant_id, ["aditi@gmail.com", "rahul@gmail.com", "zoya@gmail.com"])
    drive = FakeDrive(
        [
            doc("contract", "aditi@gmail.com"),
            doc("budget", "aditi@gmail.com", "rahul@gmail.com"),
            doc("welcome", "aditi@gmail.com", "rahul@gmail.com", "zoya@gmail.com"),
        ]
    )
    # The query sits on the contract, then the budget, then the welcome pack.
    embedder = AxisEmbedder({"contract": axis(0), "budget": axis(0, 1), "welcome": axis(1)})
    await full_crawl(admin_conn, drive, embedder, tenant_id)

    assert await vector_search_as(app_conn, tenant_id, email, axis(0)) == expected


async def test_guest_finds_her_doc_behind_many_nearer_hidden_ones(
    app_conn: AsyncConnection, admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add_users(admin_conn, tenant_id, ["aditi@gmail.com", "zoya@gmail.com"])
    hidden = [f"private-{i}" for i in range(100)]
    drive = FakeDrive(
        [doc(name, "aditi@gmail.com") for name in hidden] + [doc("welcome", "zoya@gmail.com")]
    )
    vectors = {name: axis(0, nudge=2 + i) for i, name in enumerate(hidden)} | {"welcome": axis(1)}
    await full_crawl(admin_conn, drive, AxisEmbedder(vectors), tenant_id)

    # Force the HNSW plan a large table would get: on 101 rows Postgres would rather sort.
    # Without iterative scan its 40 candidates are all hidden from Zoya and she gets nothing.
    await app_conn.execute("SET LOCAL enable_seqscan = off")
    await app_conn.execute("SET LOCAL enable_sort = off")
    assert await vector_search_as(app_conn, tenant_id, "zoya@gmail.com", axis(0)) == ["welcome"]
