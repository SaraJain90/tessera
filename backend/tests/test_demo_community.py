from uuid import UUID

from psycopg import AsyncConnection

from tessera.acl.principals import load_identity, principals_for
from tessera.dev.demo_community import (
    CONDUCT,
    MEMBERS,
    STEERING,
    KubernetesCommunity,
    create_demo_tenant,
    group_for,
    title_of,
)
from tessera.dev.demo_member import add_member
from tessera.retrieval.keyword import keyword_search
from tessera.worker.index import full_crawl

from .conftest import FakeEmbedder, requires_db

FILES = {
    "committee-code-of-conduct/incident-process.md": "# Incident process\n\nReporter zebrafinch.",
    "committee-steering/budget.md": "# Steering budget\n\nApproved kingfisher spend.",
    "sig-docs/README.md": "# Docs Special Interest Group\n\nWeekly hornbill meeting.",
}


def test_restricted_folders_map_to_their_committee() -> None:
    assert group_for("committee-code-of-conduct/incident-process.md") == CONDUCT
    assert group_for("committee-steering/budget.md") == STEERING
    assert group_for("sig-docs/README.md") == MEMBERS
    # Only the folder at the start of the path counts.
    assert group_for("sig-docs/committee-steering/notes.md") == MEMBERS


def test_title_is_the_first_heading_or_the_path() -> None:
    assert title_of("a.md", "intro\n\n# Steering Committee ##\n\n# Later") == "Steering Committee"
    assert title_of("notes/a.md", "no heading here") == "notes/a.md"


async def search_as(conn: AsyncConnection, tenant_id: UUID, email: str, query: str) -> list[str]:
    identity = await load_identity(conn, tenant_id, email)
    assert identity is not None
    hits = await keyword_search(
        conn, tenant_id=tenant_id, principals=principals_for(identity), query=query
    )
    return [h.title for h in hits]


@requires_db
async def test_newcomer_cannot_retrieve_committee_documents(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await create_demo_tenant(admin_conn, tenant_id)
    await full_crawl(admin_conn, KubernetesCommunity(FILES), FakeEmbedder(), tenant_id)

    newcomer = "newcomer@demo.example"
    assert await search_as(admin_conn, tenant_id, newcomer, "hornbill") == [
        "Docs Special Interest Group"
    ]
    assert await search_as(admin_conn, tenant_id, newcomer, "zebrafinch") == []
    assert await search_as(admin_conn, tenant_id, newcomer, "kingfisher") == []

    conduct = "conduct@demo.example"
    assert await search_as(admin_conn, tenant_id, conduct, "zebrafinch") == ["Incident process"]
    assert await search_as(admin_conn, tenant_id, conduct, "kingfisher") == []

    assert await search_as(admin_conn, tenant_id, "steering@demo.example", "kingfisher") == [
        "Steering budget"
    ]


@requires_db
async def test_demo_tenant_setup_can_run_twice(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await create_demo_tenant(admin_conn, tenant_id)
    await create_demo_tenant(admin_conn, tenant_id)
    cur = await admin_conn.execute(
        "SELECT count(*) AS n FROM group_members gm JOIN users u ON u.id = gm.user_id "
        "WHERE u.tenant_id = %s",
        (tenant_id,),
    )
    assert (await cur.fetchone())["n"] == 8


@requires_db
async def test_added_member_reads_committee_documents_and_adding_twice_is_harmless(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await create_demo_tenant(admin_conn, tenant_id)
    await full_crawl(admin_conn, KubernetesCommunity(FILES), FakeEmbedder(), tenant_id)

    assert await add_member(admin_conn, tenant_id, "Sara@Gmail.com") == 3
    assert await add_member(admin_conn, tenant_id, "sara@gmail.com") == 3
    assert await search_as(admin_conn, tenant_id, "sara@gmail.com", "kingfisher") == [
        "Steering budget"
    ]
