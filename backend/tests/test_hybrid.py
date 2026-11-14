from uuid import UUID

import pytest

from tessera.retrieval.hybrid import fuse
from tessera.retrieval.keyword import Hit


def hit(n: int) -> Hit:
    chunk_id = UUID(int=n)
    return Hit(chunk_id=chunk_id, doc_id=chunk_id, title=f"doc {n}", url=None, text="", score=0.0)


def titles(hits: list[Hit]) -> list[str]:
    return [h.title for h in hits]


def test_chunk_found_by_both_searches_beats_a_top_hit_from_one() -> None:
    by_keyword = [hit(1), hit(2)]
    by_vector = [hit(3), hit(2)]
    assert titles(fuse([by_keyword, by_vector], limit=3))[0] == "doc 2"


def test_chunk_found_by_one_search_is_kept() -> None:
    assert "doc 3" in titles(fuse([[hit(1)], [hit(3)]], limit=10))


def test_score_is_the_sum_of_reciprocal_ranks() -> None:
    fused = fuse([[hit(1), hit(2)], [hit(2)]], limit=10, k=60)
    assert fused[0].score == pytest.approx(1 / 62 + 1 / 61)


def test_limit_cuts_the_fused_list() -> None:
    assert len(fuse([[hit(i) for i in range(20)]], limit=5)) == 5


def test_ties_always_come_back_in_the_same_order() -> None:
    first = fuse([[hit(2)], [hit(1)]], limit=2)
    again = fuse([[hit(1)], [hit(2)]], limit=2)
    assert titles(first) == titles(again)


def test_no_results_fuse_to_nothing() -> None:
    assert fuse([[], []], limit=10) == []
