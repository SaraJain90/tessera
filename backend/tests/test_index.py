from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

from psycopg import AsyncConnection

from tessera.connectors.base import SourceDocument, SourcePrincipal
from tessera.dev.drive_users import add_users
from tessera.worker.index import full_crawl

from .conftest import FakeEmbedder, requires_db

pytestmark = requires_db


class FakeDrive:
    source = "google"

    def __init__(self, docs: list[SourceDocument]) -> None:
        self.docs = docs

    async def crawl(self) -> AsyncIterator[SourceDocument]:
        for doc in self.docs:
            yield doc


def doc(external_id: str, *emails: str) -> SourceDocument:
    return SourceDocument(
        source="google",
        external_id=external_id,
        title=external_id,
        url=None,
        text=f"text of {external_id}",
        updated_at=datetime(2026, 11, 9, tzinfo=UTC),
        acl=tuple(SourcePrincipal("user", e) for e in emails),
    )


async def docs_in(conn: AsyncConnection, tenant_id: UUID) -> dict[str, int]:
    cur = await conn.execute(
        """
        SELECT d.external_id, count(a.principal) AS grants
        FROM documents d LEFT JOIN doc_acl a ON a.doc_id = d.id
        WHERE d.tenant_id = %s AND d.deleted_at IS NULL
        GROUP BY d.external_id
        """,
        (tenant_id,),
    )
    return {r["external_id"]: r["grants"] for r in await cur.fetchall()}


async def test_crawling_twice_keeps_one_row_and_latest_acl(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add_users(admin_conn, tenant_id, ["aditi@gmail.com", "rahul@gmail.com"])
    await full_crawl(
        admin_conn,
        FakeDrive([doc("budget", "aditi@gmail.com", "rahul@gmail.com")]),
        FakeEmbedder(),
        tenant_id,
    )
    await full_crawl(
        admin_conn, FakeDrive([doc("budget", "aditi@gmail.com")]), FakeEmbedder(), tenant_id
    )

    assert await docs_in(admin_conn, tenant_id) == {"budget": 1}


async def test_doc_missing_from_next_crawl_is_marked_deleted(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add_users(admin_conn, tenant_id, ["aditi@gmail.com"])
    await full_crawl(
        admin_conn,
        FakeDrive([doc("a", "aditi@gmail.com"), doc("b", "aditi@gmail.com")]),
        FakeEmbedder(),
        tenant_id,
    )

    saved, removed = await full_crawl(
        admin_conn, FakeDrive([doc("a", "aditi@gmail.com")]), FakeEmbedder(), tenant_id
    )

    assert (saved, removed) == (1, 1)
    assert await docs_in(admin_conn, tenant_id) == {"a": 1}


async def test_every_saved_chunk_has_an_embedding(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add_users(admin_conn, tenant_id, ["aditi@gmail.com"])
    await full_crawl(
        admin_conn, FakeDrive([doc("a", "aditi@gmail.com")]), FakeEmbedder(), tenant_id
    )

    cur = await admin_conn.execute(
        "SELECT count(*) AS n, count(embedding) AS embedded FROM chunks WHERE tenant_id = %s",
        (tenant_id,),
    )
    assert await cur.fetchone() == {"n": 1, "embedded": 1}


async def last_synced(conn: AsyncConnection, tenant_id: UUID) -> datetime | None:
    cur = await conn.execute(
        "SELECT last_success_at FROM sync_cursors WHERE tenant_id = %s AND source = 'google'",
        (tenant_id,),
    )
    row = await cur.fetchone()
    return row["last_success_at"] if row else None


class FailingDrive(FakeDrive):
    async def crawl(self) -> AsyncIterator[SourceDocument]:
        yield doc("a")
        raise RuntimeError("Drive went away")


async def test_a_finished_crawl_records_when_it_last_succeeded(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    assert await last_synced(admin_conn, tenant_id) is None
    await full_crawl(admin_conn, FakeDrive([doc("a")]), FakeEmbedder(), tenant_id)
    first = await last_synced(admin_conn, tenant_id)
    assert first is not None

    # A crawl that fails part way must not claim a fresh sync.
    try:
        await full_crawl(admin_conn, FailingDrive([]), FakeEmbedder(), tenant_id)
    except RuntimeError:
        pass
    assert await last_synced(admin_conn, tenant_id) == first
