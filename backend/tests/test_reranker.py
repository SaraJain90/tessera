from uuid import UUID

from tessera.retrieval.keyword import Hit
from tessera.retrieval.reranker import CANDIDATES, Reranker, order_by_score


def hit(n: int) -> Hit:
    return Hit(
        chunk_id=UUID(int=n), doc_id=UUID(int=n), title=f"doc {n}", url=None, text="", score=0
    )


def test_highest_score_comes_first_and_carries_its_score() -> None:
    ordered = order_by_score([hit(1), hit(2), hit(3)], [0.1, 2.5, -1.0])
    assert [h.title for h in ordered] == ["doc 2", "doc 1", "doc 3"]
    assert ordered[0].score == 2.5


def test_ties_keep_the_incoming_order() -> None:
    ordered = order_by_score([hit(1), hit(2)], [1.0, 1.0])
    assert [h.title for h in ordered] == ["doc 1", "doc 2"]


class ReverseScorer(Reranker):
    # Skips the 600 MB model: scores rise with position, so the head comes back reversed.
    def __init__(self) -> None:
        pass

    def _score(self, query: str, texts: list[str]) -> list[float]:
        return [float(i) for i in range(len(texts))]


async def test_only_the_head_is_reordered_and_nothing_is_added_or_lost() -> None:
    hits = [hit(n) for n in range(CANDIDATES + 5)]
    reranked = await ReverseScorer().rerank("q", hits)
    assert {h.chunk_id for h in reranked} == {h.chunk_id for h in hits}
    assert reranked[0].title == f"doc {CANDIDATES - 1}"
    assert reranked[CANDIDATES:] == hits[CANDIDATES:]


async def test_no_hits_skip_the_model() -> None:
    assert await ReverseScorer().rerank("q", []) == []
