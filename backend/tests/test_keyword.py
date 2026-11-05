from uuid import UUID

from tessera.retrieval.keyword import keyword_search

TENANT = UUID("00000000-0000-0000-0000-000000000001")


async def test_empty_principals_return_nothing_without_querying() -> None:
    hits = await keyword_search(None, tenant_id=TENANT, principals=[], query="sponsor")
    assert hits == []


async def test_blank_query_returns_nothing_without_querying() -> None:
    hits = await keyword_search(None, tenant_id=TENANT, principals=["anyone"], query="   ")
    assert hits == []
