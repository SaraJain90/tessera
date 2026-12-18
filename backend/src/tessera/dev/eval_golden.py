"""Recall@10 on the golden set, searching the demo tenant as the eval user (docs/decisions/0010)."""

import asyncio
import json
import logging
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.acl.principals import load_identity, set_scope
from tessera.config import get_settings
from tessera.dev.demo_community import DEMO_TENANT
from tessera.retrieval.embedder import Embedder
from tessera.retrieval.hybrid import hybrid_search
from tessera.retrieval.keyword import Hit, keyword_search
from tessera.retrieval.reranker import Reranker
from tessera.retrieval.vector import vector_search

log = logging.getLogger("tessera.eval_golden")

GOLDEN_SET = Path(__file__).parents[3] / "evals" / "golden.jsonl"
EVAL_USER = "eval@demo.example"
MODES = ("keyword", "vector", "hybrid", "rerank-small", "rerank-large")
K = 10
# Several chunks often come from one document, so fetch enough to fill K distinct documents.
CHUNKS_PER_QUERY = 50


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    docs: frozenset[str]


def load_golden(path: Path = GOLDEN_SET) -> list[Question]:
    questions = []
    for line in path.read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            questions.append(Question(row["id"], row["question"], frozenset(row["docs"])))
    return questions


def top_documents(hits: list[Hit], k: int = K) -> list[UUID]:
    """The first k distinct documents, in the order their best chunk ranked."""
    seen: list[UUID] = []
    for hit in hits:
        if hit.doc_id not in seen:
            seen.append(hit.doc_id)
            if len(seen) == k:
                break
    return seen


def recall(found: list[str], expected: frozenset[str]) -> float:
    return len(expected.intersection(found)) / len(expected)


async def search(
    conn: AsyncConnection,
    mode: str,
    principals: list[str],
    query: str,
    embedding: list[float],
    reranker: Reranker | None,
) -> list[Hit]:
    scope = {"tenant_id": DEMO_TENANT, "principals": principals, "limit": CHUNKS_PER_QUERY}
    if mode == "keyword":
        return await keyword_search(conn, query=query, **scope)
    if mode == "vector":
        return await vector_search(conn, embedding=embedding, **scope)
    fused = await hybrid_search(conn, query=query, embedding=embedding, **scope)
    return await reranker.rerank(query, fused) if reranker else fused


async def evaluate(mode: str) -> None:
    url = get_settings().database_url
    if not url:
        raise SystemExit("TESSERA_DATABASE_URL is not set")
    questions = load_golden()
    embedder = None if mode == "keyword" else Embedder()
    reranker = Reranker(mode.removeprefix("rerank-")) if mode.startswith("rerank-") else None
    recalls: list[float] = []
    latencies_ms: list[float] = []
    misses: list[str] = []
    # The API's role, so Row Level Security applies exactly as it does for a real request.
    async with await AsyncConnection.connect(url, row_factory=dict_row) as conn:
        for q in questions:
            started = time.perf_counter()
            # Keyword search never uses the vector, so its latency leaves out the model.
            embedding = [] if mode == "keyword" else (await embedder.embed([q.question]))[0]
            async with conn.transaction():
                identity = await load_identity(conn, DEMO_TENANT, EVAL_USER)
                if identity is None:
                    raise SystemExit(f"{EVAL_USER} not found, run make demo-load first")
                principals = await set_scope(conn, identity)
                hits = await search(conn, mode, principals, q.question, embedding, reranker)
                doc_ids = top_documents(hits)
                cur = await conn.execute(
                    "SELECT id, external_id FROM documents WHERE id = ANY(%s)", (doc_ids,)
                )
                paths = {r["id"]: r["external_id"] for r in await cur.fetchall()}
            latencies_ms.append((time.perf_counter() - started) * 1000)
            score = recall([paths[d] for d in doc_ids], q.docs)
            recalls.append(score)
            if score < 1:
                misses.append(f"  {q.id} ({score:.2f}): {q.question}")

    p95 = statistics.quantiles(latencies_ms, n=20)[-1] if len(latencies_ms) > 1 else latencies_ms[0]
    log.info(
        "%s on %d questions: recall@%d %.3f, latency p50 %.0f ms, p95 %.0f ms",
        mode,
        len(questions),
        K,
        statistics.fmean(recalls),
        statistics.median(latencies_ms),
        p95,
    )
    if misses:
        log.info("Not fully found:\n%s", "\n".join(misses))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    mode = sys.argv[1] if len(sys.argv) > 1 else "hybrid"
    if mode not in MODES:
        raise SystemExit(f"usage: make eval MODE={'|'.join(MODES)}")
    asyncio.run(evaluate(mode))
