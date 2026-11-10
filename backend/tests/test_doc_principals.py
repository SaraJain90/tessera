from uuid import UUID

from psycopg import AsyncConnection

from tessera.acl.doc_principals import Directory, doc_principals, load_directory
from tessera.connectors.base import SourcePrincipal

from .conftest import requires_db

RAHUL = UUID("00000000-0000-0000-0000-0000000000aa")
CORE_TEAM = UUID("00000000-0000-0000-0000-0000000000bb")


def directory(link_shared_visibility: str = "explicit_only") -> Directory:
    return Directory(
        users={"rahul@gmail.com": RAHUL},
        groups={"core@googlegroups.com": CORE_TEAM},
        link_shared_visibility=link_shared_visibility,
    )


def test_known_user_and_group_map_to_their_ids() -> None:
    acl = (
        SourcePrincipal("user", "rahul@gmail.com"),
        SourcePrincipal("group", "core@googlegroups.com"),
    )
    assert doc_principals(acl, directory()) == [f"group:{CORE_TEAM}", f"user:{RAHUL}"]


def test_share_with_unknown_email_grants_nothing() -> None:
    assert doc_principals((SourcePrincipal("user", "stranger@gmail.com"),), directory()) == []


def test_link_share_grants_nothing_by_default() -> None:
    assert doc_principals((SourcePrincipal("link"),), directory()) == []


def test_link_share_reaches_tenant_only_when_admin_opted_in() -> None:
    assert doc_principals((SourcePrincipal("link"),), directory("tenant")) == ["anyone"]


def test_public_doc_and_domain_grant_keep_their_scope() -> None:
    acl = (SourcePrincipal("anyone"), SourcePrincipal("domain", "college.edu"))
    assert doc_principals(acl, directory()) == ["anyone", "domain:college.edu"]


@requires_db
async def test_directory_matches_group_emails_in_any_case(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await admin_conn.execute(
        "INSERT INTO users (tenant_id, email) VALUES (%s, 'rahul@gmail.com')", (tenant_id,)
    )
    await admin_conn.execute(
        "INSERT INTO groups (tenant_id, source, external_id, name) "
        "VALUES (%s, 'google', 'Core@GoogleGroups.com', 'Core')",
        (tenant_id,),
    )
    found = await load_directory(admin_conn, tenant_id, "google")
    assert list(found.users) == ["rahul@gmail.com"]
    assert list(found.groups) == ["core@googlegroups.com"]
    assert found.link_shared_visibility == "explicit_only"
