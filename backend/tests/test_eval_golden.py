from pathlib import Path
from uuid import UUID

import pytest

from tessera.dev.eval_golden import load_golden, recall, top_documents
from tessera.retrieval.keyword import Hit


def hit(chunk: int, doc: int) -> Hit:
    return Hit(
        chunk_id=UUID(int=chunk), doc_id=UUID(int=doc), title="", url=None, text="", score=0.0
    )


def test_chunks_from_one_document_count_once() -> None:
    hits = [hit(1, doc=7), hit(2, doc=7), hit(3, doc=8)]
    assert top_documents(hits) == [UUID(int=7), UUID(int=8)]


def test_documents_past_k_are_dropped() -> None:
    hits = [hit(n, doc=n) for n in range(15)]
    assert len(top_documents(hits, k=10)) == 10


def test_recall_is_the_share_of_labelled_documents_found() -> None:
    expected = frozenset({"a.md", "b.md"})
    assert recall(["a.md", "z.md"], expected) == pytest.approx(0.5)
    assert recall(["b.md", "a.md"], expected) == 1.0


def test_golden_set_lines_load_as_questions(tmp_path: Path) -> None:
    path = tmp_path / "golden.jsonl"
    path.write_text(
        '{"id": "q1", "question": "how do I join a SIG?", "docs": ["sig-list.md"], '
        '"quote": "x", "lang": "en"}\n\n'
    )
    [question] = load_golden(path)
    assert question.docs == frozenset({"sig-list.md"})


def test_checked_in_golden_set_names_only_unique_ids() -> None:
    ids = [q.id for q in load_golden()]
    assert len(ids) == len(set(ids))
