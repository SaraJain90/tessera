import pytest
from huggingface_hub import try_to_load_from_cache

from tessera.retrieval.embedder import (
    DIMENSIONS,
    MODEL_FILE,
    MODEL_REPO,
    MODEL_REVISION,
    Embedder,
)

pytestmark = pytest.mark.skipif(
    not isinstance(try_to_load_from_cache(MODEL_REPO, MODEL_FILE, revision=MODEL_REVISION), str),
    reason="BGE-M3 is not downloaded, run `make crawl` once",
)

BUDGET = "Food (Saffron Caterers): Rs 90,000. Decorations (Rangoli Decor): Rs 45,000."
VENUE = "Guests and speakers use Gate 3 on the east side. Parking is behind the library."


@pytest.fixture(scope="module")
def embedder() -> Embedder:
    return Embedder()


def similarity(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


async def test_vectors_have_1024_dims_and_unit_length(embedder: Embedder) -> None:
    [vector] = await embedder.embed(["hello"])
    assert len(vector) == DIMENSIONS
    assert similarity(vector, vector) == pytest.approx(1.0, abs=1e-3)


async def test_question_is_closer_to_its_answer_without_sharing_words(embedder: Embedder) -> None:
    question, budget, venue = await embedder.embed(
        ["how much are we spending on meals", BUDGET, VENUE]
    )
    assert similarity(question, budget) > similarity(question, venue)


async def test_hinglish_question_finds_english_text(embedder: Embedder) -> None:
    question, budget, venue = await embedder.embed(
        ["guest log gaadi kahan park karenge", BUDGET, VENUE]
    )
    assert similarity(question, venue) > similarity(question, budget)
