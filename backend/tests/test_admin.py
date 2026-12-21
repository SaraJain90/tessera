"""Community admins (docs/decisions/0012): the site checks is_admin, the database again."""

from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from psycopg import AsyncConnection, errors

from tessera import admin
from tessera.acl.principals import load_identity, set_scope
from tessera.api.main import SESSION_COOKIE
from tessera.auth.sessions import create_session
from tessera.dev.make_admin import make_admin
from tessera.dev.seed import ADITI, CORE_TEAM, OTHER_TENANT, RAHUL, TENANT

from .conftest import requires_db

pytestmark = requires_db


@pytest.fixture
async def aditi_is_admin(admin_conn: AsyncConnection) -> AsyncIterator[None]:
    assert await make_admin(admin_conn, TENANT, "Aditi@College.edu")
    yield
    await admin_conn.execute("UPDATE users SET is_admin = false WHERE id = %s", (ADITI,))
    await admin_conn.execute(
        "DELETE FROM users WHERE tenant_id = %s AND email LIKE 'new.%%'", (TENANT,)
    )


async def scoped(conn: AsyncConnection, email: str, tenant: UUID = TENANT) -> None:
    identity = await load_identity(conn, tenant, email)
    assert identity is not None
    await set_scope(conn, identity)


# The database's own check, called the way the API role would call it.


async def test_a_member_who_is_not_admin_is_refused_by_the_database(
    app_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await scoped(app_conn, "rahul@college.edu")
    with pytest.raises(admin.NotAdmin):
        await admin.overview(app_conn)


async def test_an_unscoped_call_is_refused(app_conn: AsyncConnection, aditi_is_admin: None) -> None:
    with pytest.raises(admin.NotAdmin):
        await admin.set_member(app_conn, "new.person@college.edu", [])


async def test_admin_of_one_community_is_not_admin_of_another(
    app_conn: AsyncConnection, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await admin_conn.execute(
        "INSERT INTO users (tenant_id, email) VALUES (%s, 'aditi@college.edu')", (OTHER_TENANT,)
    )
    try:
        await scoped(app_conn, "aditi@college.edu", OTHER_TENANT)
        with pytest.raises(admin.NotAdmin):
            await admin.overview(app_conn)
    finally:
        await admin_conn.execute("DELETE FROM users WHERE tenant_id = %s", (OTHER_TENANT,))


async def test_the_api_role_still_cannot_write_users_directly(app_conn: AsyncConnection) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        await app_conn.execute(
            "INSERT INTO users (tenant_id, email) VALUES (%s, 'sneaky@college.edu')", (TENANT,)
        )


async def test_overview_counts_documents_without_returning_any_text(
    app_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await scoped(app_conn, "aditi@college.edu")
    found = await admin.overview(app_conn)
    [google] = found.sources
    # Seed: six documents in this tenant, including ones Aditi can't open herself.
    assert (google.source, google.documents) == ("google", 6)
    assert [g.name for g in found.groups] == ["Core team"]
    assert [m.email for m in found.members] == [
        "aditi@college.edu",
        "rahul@college.edu",
        "zoya.guest@gmail.com",
    ]


async def test_a_new_member_shows_as_invited_until_they_sign_in(
    app_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await scoped(app_conn, "aditi@college.edu")
    await admin.set_member(app_conn, "new.invite@college.edu", [])
    members = {m.email: m for m in (await admin.overview(app_conn)).members}
    assert members["new.invite@college.edu"].last_signed_in_at is None


async def test_set_member_adds_and_then_replaces_groups(
    app_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await scoped(app_conn, "aditi@college.edu")
    member = await admin.set_member(app_conn, "New.Person@College.edu", [CORE_TEAM])
    assert member == await admin.set_member(app_conn, "new.person@college.edu", [])
    members = {m.email: m for m in (await admin.overview(app_conn)).members}
    assert members["new.person@college.edu"].group_ids == ()


async def test_a_group_from_another_community_is_refused(
    app_conn: AsyncConnection, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    cur = await admin_conn.execute(
        "INSERT INTO groups (tenant_id, source, external_id, name) "
        "VALUES (%s, 'google', 'rivals', 'Rivals') RETURNING id",
        (OTHER_TENANT,),
    )
    rivals = (await cur.fetchone())["id"]
    await scoped(app_conn, "aditi@college.edu")
    with pytest.raises(admin.BadRequest):
        await admin.set_member(app_conn, "new.person@college.edu", [rivals])


async def test_bad_email_is_refused(app_conn: AsyncConnection, aditi_is_admin: None) -> None:
    await scoped(app_conn, "aditi@college.edu")
    with pytest.raises(admin.BadRequest):
        await admin.set_member(app_conn, "not an email", [])


async def test_admins_cannot_be_removed(app_conn: AsyncConnection, aditi_is_admin: None) -> None:
    await scoped(app_conn, "aditi@college.edu")
    with pytest.raises(admin.Refused):
        await admin.remove_member(app_conn, ADITI)


async def test_removing_someone_outside_the_community_is_not_found(
    app_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await scoped(app_conn, "aditi@college.edu")
    with pytest.raises(admin.NotFound):
        await admin.remove_member(app_conn, UUID(int=12345))


async def test_make_admin_needs_an_existing_member(admin_conn: AsyncConnection) -> None:
    assert not await make_admin(admin_conn, TENANT, "nobody@college.edu")


# The API on top.


async def sign_in(client: httpx.AsyncClient, admin_conn: AsyncConnection, user: UUID) -> str:
    cookie = await create_session(admin_conn, user, "college.edu")
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, cookie)
    return cookie


async def test_me_says_who_is_admin(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await sign_in(client, admin_conn, ADITI)
    assert (await client.get("/auth/me")).json()["is_admin"] is True
    await sign_in(client, admin_conn, RAHUL)
    assert (await client.get("/auth/me")).json()["is_admin"] is False


async def test_non_admin_gets_403_from_every_admin_endpoint(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await sign_in(client, admin_conn, RAHUL)
    assert (await client.get("/admin/overview")).status_code == 403
    r = await client.put("/admin/members", json={"email": "new.x@college.edu", "group_ids": []})
    assert r.status_code == 403
    assert (await client.delete(f"/admin/members/{RAHUL}")).status_code == 403


async def test_admin_adds_a_member_who_can_then_search(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await sign_in(client, admin_conn, ADITI)
    overview = (await client.get("/admin/overview")).json()
    assert overview["community"] == "Dev college club"
    r = await client.put(
        "/admin/members",
        json={"email": "new.member@college.edu", "group_ids": [str(CORE_TEAM)]},
    )
    assert r.status_code == 200
    new_member = UUID(r.json()["user_id"])

    await sign_in(client, admin_conn, new_member)
    r = await client.get("/search", params={"q": "decorations"})
    assert [h["title"] for h in r.json()["hits"]] == ["Fest budget plan"]


async def test_removing_a_member_ends_their_session(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await sign_in(client, admin_conn, ADITI)
    r = await client.put("/admin/members", json={"email": "new.leaver@college.edu"})
    leaver = UUID(r.json()["user_id"])
    leaver_cookie = await create_session(admin_conn, leaver, "college.edu")

    assert (await client.delete(f"/admin/members/{leaver}")).status_code == 204

    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, leaver_cookie)
    assert (await client.get("/search", params={"q": "fest"})).status_code == 401


async def test_removing_an_admin_is_a_conflict(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await sign_in(client, admin_conn, ADITI)
    assert (await client.delete(f"/admin/members/{ADITI}")).status_code == 409


async def test_admin_sees_every_title_and_who_can_open_it(
    app_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await scoped(app_conn, "aditi@college.edu")
    found = {d.title: d.access for d in await admin.documents(app_conn, "google")}
    assert found == {
        "Sponsor contracts 2026": ("aditi@college.edu",),
        "Fest budget plan": ("Core team (group)",),
        "Volunteer schedule": ("Anyone at college.edu",),
        "Guest speaker welcome pack": ("Core team (group)", "zoya.guest@gmail.com"),
        "Fest FAQ": ("Everyone in the community",),
        # Shared with nobody Tessera knows, so nobody here can open it.
        "Unsynced draft": (),
    }


async def test_a_member_cannot_list_documents(
    app_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await scoped(app_conn, "rahul@college.edu")
    with pytest.raises(admin.NotAdmin):
        await admin.documents(app_conn, "google")


async def test_document_list_gives_titles_and_access_but_no_text(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await sign_in(client, admin_conn, RAHUL)
    assert (await client.get("/admin/sources/google/documents")).status_code == 403

    await sign_in(client, admin_conn, ADITI)
    r = await client.get("/admin/sources/google/documents")
    assert r.status_code == 200
    assert {d["title"] for d in r.json()} >= {"Sponsor contracts 2026", "Fest FAQ"}
    assert all(set(d) == {"doc_id", "title", "url", "updated_at", "access"} for d in r.json())


async def test_communities_say_where_you_are_admin(
    client: httpx.AsyncClient, admin_conn: AsyncConnection, aditi_is_admin: None
) -> None:
    await sign_in(client, admin_conn, ADITI)
    [community] = (await client.get("/auth/me")).json()["communities"]
    assert community["is_admin"] is True
