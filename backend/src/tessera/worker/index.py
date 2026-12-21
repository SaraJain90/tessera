import hashlib
from uuid import UUID

from psycopg import AsyncConnection

from tessera.acl.doc_principals import doc_principals, load_directory
from tessera.connectors.base import Crawler, Source, SourceDocument
from tessera.retrieval.embedder import Embedder, vector_literal
from tessera.worker.chunker import Chunk, chunk_text


async def save_document(
    conn: AsyncConnection,
    tenant_id: UUID,
    doc: SourceDocument,
    principals: list[str],
    chunks: list[Chunk],
    embeddings: list[list[float]],
) -> UUID:
    """Upsert the document and replace its ACL and chunks. Call inside a transaction."""
    cur = await conn.execute(
        """
        INSERT INTO documents
            (tenant_id, source, external_id, title, url, parent_ids, content_hash, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (tenant_id, source, external_id) DO UPDATE SET
            title = EXCLUDED.title,
            url = EXCLUDED.url,
            parent_ids = EXCLUDED.parent_ids,
            content_hash = EXCLUDED.content_hash,
            updated_at = EXCLUDED.updated_at,
            deleted_at = NULL
        RETURNING id
        """,
        (
            tenant_id,
            doc.source,
            doc.external_id,
            doc.title,
            doc.url,
            list(doc.parent_ids),
            hashlib.sha256(doc.text.encode()).hexdigest(),
            doc.updated_at,
        ),
    )
    doc_id = (await cur.fetchone())["id"]
    await conn.execute("DELETE FROM doc_acl WHERE doc_id = %s", (doc_id,))
    async with conn.cursor() as cur:
        await cur.executemany(
            "INSERT INTO doc_acl (doc_id, tenant_id, principal) VALUES (%s, %s, %s)",
            [(doc_id, tenant_id, p) for p in principals],
        )
        # Same transaction as doc_acl, so a chunk never carries stale principals.
        # TODO(week 5): keep chunks whose span_hash is unchanged, so they skip re-embedding.
        await cur.execute("DELETE FROM chunks WHERE doc_id = %s", (doc_id,))
        await cur.executemany(
            "INSERT INTO chunks (doc_id, tenant_id, ord, text, span_hash, principals, embedding) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s::vector)",
            [
                (doc_id, tenant_id, c.ord, c.text, c.span_hash, principals, vector_literal(e))
                for c, e in zip(chunks, embeddings, strict=True)
            ],
        )
    return doc_id


async def mark_missing_deleted(
    conn: AsyncConnection, tenant_id: UUID, source: Source, seen: list[str]
) -> int:
    """Tombstone documents a full crawl no longer found, and drop their chunks."""
    cur = await conn.execute(
        """
        UPDATE documents SET deleted_at = now()
        WHERE tenant_id = %s AND source = %s AND deleted_at IS NULL
          AND NOT (external_id = ANY(%s))
        RETURNING id
        """,
        (tenant_id, source, seen),
    )
    gone = [r["id"] for r in await cur.fetchall()]
    if gone:
        await conn.execute("DELETE FROM chunks WHERE doc_id = ANY(%s)", (gone,))
    return len(gone)


async def full_crawl(
    conn: AsyncConnection, connector: Crawler, embedder: Embedder, tenant_id: UUID
) -> tuple[int, int]:
    """Index every document the connector returns. Returns (saved, tombstoned)."""
    directory = await load_directory(conn, tenant_id, connector.source)
    seen: list[str] = []
    async for doc in connector.crawl():
        chunks = chunk_text(doc.text)
        # Embedding is slow, so it happens before the transaction opens and holds no locks.
        embeddings = await embedder.embed([c.text for c in chunks])
        async with conn.transaction():
            await save_document(
                conn, tenant_id, doc, doc_principals(doc.acl, directory), chunks, embeddings
            )
        seen.append(doc.external_id)
    # Only reached when the whole crawl succeeded, so a failed run never deletes anything.
    async with conn.transaction():
        removed = await mark_missing_deleted(conn, tenant_id, connector.source, seen)
        # Shown to admins as "last synced".
        await conn.execute(
            "INSERT INTO sync_cursors (tenant_id, source, last_success_at) "
            "VALUES (%s, %s, now()) ON CONFLICT (tenant_id, source) "
            "DO UPDATE SET last_success_at = EXCLUDED.last_success_at",
            (tenant_id, connector.source),
        )
    return len(seen), removed
