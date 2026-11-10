from tessera.worker.chunker import chunk_text


def test_short_doc_becomes_one_chunk_with_paragraphs_kept() -> None:
    chunks = chunk_text(
        "Budget\r\n\r\n\r\nFood: Rs 90,000\r\nDecor: Rs 45,000\r\n\r\nSurplus: 20,000"
    )
    assert [c.text for c in chunks] == [
        "Budget\n\nFood: Rs 90,000\nDecor: Rs 45,000\n\nSurplus: 20,000"
    ]


def test_long_doc_splits_only_between_paragraphs() -> None:
    paragraphs = ["a" * 60, "b" * 60, "c" * 60]
    chunks = chunk_text("\n\n".join(paragraphs), max_chars=130)
    assert [c.text for c in chunks] == [f"{'a' * 60}\n\n{'b' * 60}", "c" * 60]
    assert [c.ord for c in chunks] == [0, 1]


def test_paragraph_longer_than_limit_splits_on_words() -> None:
    chunks = chunk_text(" ".join(["word"] * 50), max_chars=40)
    assert len(chunks) > 1
    assert all(len(c.text) <= 40 for c in chunks)
    assert " ".join(c.text for c in chunks) == " ".join(["word"] * 50)


def test_editing_one_paragraph_changes_only_its_chunk() -> None:
    before = chunk_text("\n\n".join(["a" * 80, "b" * 80, "c" * 80]), max_chars=100)
    after = chunk_text("\n\n".join(["a" * 80, "B" * 80, "c" * 80]), max_chars=100)
    changed = [old.span_hash != new.span_hash for old, new in zip(before, after, strict=True)]
    assert changed == [False, True, False]


def test_empty_doc_has_no_chunks() -> None:
    assert chunk_text("\r\n\r\n  ") == []
