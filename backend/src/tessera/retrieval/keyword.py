from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection

# Every retrieval path uses this filter, on top of RLS (docs/decisions/0004).
ACL_FILTER = """
    c.tenant_id = %(tenant_id)s
    AND c.principals && %(principals)s::text[]
    AND d.deleted_at IS NULL
"""


@dataclass(frozen=True)
class Hit:
    chunk_id: UUID
    doc_id: UUID
    title: str
    url: str | None
    text: str
    score: float


async def keyword_search(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    principals: list[str],
    query: str,
    limit: int = 10,
) -> list[Hit]:
    if not principals or not query.strip():
        return []
    # websearch_to_tsquery never raises on user input, unlike to_tsquery.
    cur = await conn.execute(
        f"""
        SELECT c.id AS chunk_id, d.id AS doc_id, d.title, d.url, c.text,
               ts_rank_cd(c.tsv, q) AS score
        FROM chunks c
        JOIN documents d ON d.id = c.doc_id,
             websearch_to_tsquery('simple', %(query)s) q
        WHERE {ACL_FILTER}
          AND c.tsv @@ q
        ORDER BY score DESC, c.id
        LIMIT %(limit)s
        """,
        {"tenant_id": tenant_id, "principals": principals, "query": query, "limit": limit},
    )
    return [Hit(**row) for row in await cur.fetchall()]
