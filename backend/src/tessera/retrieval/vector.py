from uuid import UUID

from psycopg import AsyncConnection

from tessera.retrieval.embedder import vector_literal
from tessera.retrieval.keyword import ACL_FILTER, Hit


async def vector_search(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    principals: list[str],
    embedding: list[float],
    limit: int = 10,
) -> list[Hit]:
    """Nearest chunks by cosine distance. Call inside the transaction that ran `set_scope`."""
    if not principals:
        return []
    # HNSW returns its 40 nearest candidates before the ACL filter runs, so a user who can
    # open few docs would get nothing back. Iterative scan keeps searching until enough
    # visible rows are found. Transaction-local, like the RLS scope.
    await conn.execute("SELECT set_config('hnsw.iterative_scan', 'strict_order', true)")
    cur = await conn.execute(
        f"""
        SELECT c.id AS chunk_id, d.id AS doc_id, d.title, d.url, c.text,
               1 - (c.embedding <=> %(embedding)s::vector) AS score
        FROM chunks c
        JOIN documents d ON d.id = c.doc_id
        WHERE {ACL_FILTER}
          AND c.embedding IS NOT NULL
        ORDER BY c.embedding <=> %(embedding)s::vector
        LIMIT %(limit)s
        """,
        {
            "tenant_id": tenant_id,
            "principals": principals,
            "embedding": vector_literal(embedding),
            "limit": limit,
        },
    )
    return [Hit(**row) for row in await cur.fetchall()]
