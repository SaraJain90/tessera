from uuid import UUID

from tessera.retrieval.keyword import keyword_search, keyword_terms

TENANT = UUID("00000000-0000-0000-0000-000000000001")


async def test_empty_principals_return_nothing_without_querying() -> None:
    hits = await keyword_search(None, tenant_id=TENANT, principals=[], query="sponsor")
    assert hits == []


async def test_blank_query_returns_nothing_without_querying() -> None:
    hits = await keyword_search(None, tenant_id=TENANT, principals=["anyone"], query="   ")
    assert hits == []


def test_question_words_are_dropped_and_the_rest_joined_with_or() -> None:
    assert keyword_terms("How often does a SIG have to hold meetings?") == (
        "often | sig | hold | meetings"
    )


def test_hinglish_fillers_are_dropped() -> None:
    assert keyword_terms("CoC committee ka term kitne saal ka hota hai?") == (
        "coc | committee | term | saal"
    )


def test_tsquery_operators_in_user_input_are_split_away() -> None:
    assert keyword_terms("sponsor & !contract | (draft):*") == "sponsor | contract | draft"


def test_repeated_words_appear_once() -> None:
    assert keyword_terms("sponsor sponsor SPONSOR") == "sponsor"


async def test_query_of_only_fillers_returns_nothing_without_querying() -> None:
    hits = await keyword_search(None, tenant_id=TENANT, principals=["anyone"], query="kya hai?")
    assert hits == []
