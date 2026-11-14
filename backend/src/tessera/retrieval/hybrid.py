from dataclasses import replace
from uuid import UUID

from psycopg import AsyncConnection

from tessera.retrieval.keyword import Hit, keyword_search
from tessera.retrieval.vector import vector_search

# The constant from the original RRF paper (Cormack et al., 2009). A larger k narrows the gap
# between neighbouring ranks, so one list's top hit can't outweigh agreement between both.
RRF_K = 60
# Each list goes deeper than the final limit, so a chunk ranked 30th by one search and 5th by
# the other can still rise.
CANDIDATES = 50


def fuse(rankings: list[list[Hit]], limit: int, k: int = RRF_K) -> list[Hit]:
    """Reciprocal rank fusion: every list adds 1 / (k + rank) to a chunk's score.

    Only reorders what the searches returned, so it can never add a chunk they filtered out.
    """
    scores: dict[UUID, float] = {}
    hits: dict[UUID, Hit] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1 / (k + rank)
            hits.setdefault(hit.chunk_id, hit)
    # Chunk id breaks ties, so the same query always returns the same order.
    order = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], str(chunk_id)))
    return [replace(hits[c], score=scores[c]) for c in order[:limit]]


async def hybrid_search(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    principals: list[str],
    query: str,
    embedding: list[float],
    limit: int = 10,
) -> list[Hit]:
    """Keyword and vector results fused by rank. Call inside the transaction that ran
    `set_scope`."""
    by_keyword = await keyword_search(
        conn, tenant_id=tenant_id, principals=principals, query=query, limit=CANDIDATES
    )
    by_vector = await vector_search(
        conn, tenant_id=tenant_id, principals=principals, embedding=embedding, limit=CANDIDATES
    )
    return fuse([by_keyword, by_vector], limit)
