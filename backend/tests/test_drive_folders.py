"""Admins choose which Drive folders Tessera reads (docs/decisions/0014)."""

from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from psycopg import AsyncConnection

from tessera import admin
from tessera.connectors.google_drive import DriveFolder, GoogleDrive
from tessera.dev.seed import ADITI, RAHUL, TENANT
from tessera.worker.index import full_crawl
from tessera.worker.sync import apply_folder_choice

from .conftest import FakeEmbedder, requires_db
from .test_admin import aditi_is_admin, scoped, sign_in  # noqa: F401  (fixture used by name)

pytestmark = requires_db

FOLDERS = [
    DriveFolder("club", "Club"),
    DriveFolder("events", "Events", ("club",)),
    DriveFolder("fest", "Fest 2027", ("events",)),
    DriveFolder("private", "Private"),
]


@pytest.fixture
async def clean_folders(admin_conn: AsyncConnection) -> AsyncIterator[None]:
    yield
    for table in ("drive_folders", "source_folders", "sync_requests"):
        await admin_conn.execute(f"DELETE FROM {table} WHERE tenant_id = %s", (TENANT,))


def offline_drive() -> GoogleDrive:
    return GoogleDrive(httpx.AsyncClient(), "id", "secret", "refresh")


async def choose(conn: AsyncConnection, tenant: UUID, *folder_ids: str) -> None:
    for folder_id in folder_ids:
        await conn.execute(
            "INSERT INTO source_folders (tenant_id, source, folder_id) VALUES (%s, 'google', %s)",
            (tenant, folder_id),
        )


# What the worker does with the choice


async def test_with_no_choice_the_whole_drive_is_read(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    drive = offline_drive()
    assert await apply_folder_choice(admin_conn, tenant_id, drive, FOLDERS) == []
    assert drive.only_in is None
    cur = await admin_conn.execute(
        "SELECT count(*) AS n FROM drive_folders WHERE tenant_id = %s", (tenant_id,)
    )
    assert (await cur.fetchone())["n"] == 4


async def test_a_chosen_folder_limits_the_crawl_to_it_and_its_subfolders(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await choose(admin_conn, tenant_id, "events")
    drive = offline_drive()
    assert await apply_folder_choice(admin_conn, tenant_id, drive, FOLDERS) == []
    assert drive.only_in == {"events", "fest"}


async def test_a_chosen_folder_that_disappeared_reads_nothing_and_says_so(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await choose(admin_conn, tenant_id, "gone")
    drive = offline_drive()
    [notice] = await apply_folder_choice(admin_conn, tenant_id, drive, FOLDERS)
    assert "1 chosen Drive folder can no longer be found" in notice
    # Not None: an empty set reads nothing. It must never fall back to the whole Drive.
    assert drive.only_in == set()


async def test_docs_outside_the_choice_leave_the_index_on_the_next_sync(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    files = [
        {"id": "budget", "name": "Budget", "parents": ["fest"]},
        {"id": "diary", "name": "Diary", "parents": ["private"]},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        if request.url.path.endswith("/export"):
            return httpx.Response(200, text="some text")
        return httpx.Response(
            200,
            json={
                "files": [
                    {**f, "modifiedTime": "2026-12-01T10:00:00.000Z", "permissions": []}
                    for f in files
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        drive = GoogleDrive(client, "id", "secret", "refresh")
        await apply_folder_choice(admin_conn, tenant_id, drive, FOLDERS)
        assert await full_crawl(admin_conn, drive, FakeEmbedder(), tenant_id) == (2, 0)

        await choose(admin_conn, tenant_id, "club")
        await apply_folder_choice(admin_conn, tenant_id, drive, FOLDERS)
        assert await full_crawl(admin_conn, drive, FakeEmbedder(), tenant_id) == (1, 1)

    cur = await admin_conn.execute(
        "SELECT external_id FROM documents "
        "WHERE tenant_id = %s AND deleted_at IS NULL ORDER BY external_id",
        (tenant_id,),
    )
    assert [r["external_id"] for r in await cur.fetchall()] == ["budget"]


# The admin functions, called the way the API role calls them


@pytest.mark.usefixtures("aditi_is_admin")
async def test_a_member_cannot_see_or_change_the_folders(
    app_conn: AsyncConnection,
) -> None:
    await scoped(app_conn, "rahul@college.edu")
    # Each in its own savepoint: a refused call aborts the transaction it ran in.
    with pytest.raises(admin.NotAdmin):
        async with app_conn.transaction():
            await admin.drive_folders(app_conn)
    with pytest.raises(admin.NotAdmin):
        async with app_conn.transaction():
            await admin.set_drive_folders(app_conn, [])


async def test_the_api_role_cannot_touch_the_folder_tables_directly(
    app_conn: AsyncConnection,
) -> None:
    with pytest.raises(Exception, match="permission denied"):
        await app_conn.execute("SELECT * FROM source_folders")


@pytest.mark.usefixtures("aditi_is_admin")
async def test_only_folders_from_the_last_sync_can_be_chosen(
    app_conn: AsyncConnection,
    admin_conn: AsyncConnection,
    clean_folders: None,
) -> None:
    await apply_folder_choice(admin_conn, TENANT, offline_drive(), FOLDERS)
    await scoped(app_conn, "aditi@college.edu")
    with pytest.raises(admin.BadRequest, match="not in this community's Drive"):
        await admin.set_drive_folders(app_conn, ["someone-elses-folder"])


@pytest.mark.usefixtures("aditi_is_admin")
async def test_choosing_folders_saves_them_and_queues_a_sync(
    app_conn: AsyncConnection,
    admin_conn: AsyncConnection,
    clean_folders: None,
) -> None:
    await apply_folder_choice(admin_conn, TENANT, offline_drive(), FOLDERS)
    await scoped(app_conn, "aditi@college.edu")
    assert await admin.set_drive_folders(app_conn, ["events"]) is True
    assert await admin.set_drive_folders(app_conn, ["events", "club"]) is False  # already queued

    found = {f.folder_id: f for f in await admin.drive_folders(app_conn)}
    assert {k for k, f in found.items() if f.chosen} == {"events", "club"}
    assert found["fest"].parent_ids == ("events",)


@pytest.mark.usefixtures("aditi_is_admin")
async def test_a_chosen_folder_that_disappeared_still_shows_without_a_name(
    app_conn: AsyncConnection,
    admin_conn: AsyncConnection,
    clean_folders: None,
) -> None:
    await choose(admin_conn, TENANT, "gone")
    await apply_folder_choice(admin_conn, TENANT, offline_drive(), FOLDERS)
    await scoped(app_conn, "aditi@college.edu")
    found = {f.folder_id: f for f in await admin.drive_folders(app_conn)}
    assert found["gone"].name is None and found["gone"].chosen
    # Kept when the admin saves again without changing it.
    assert await admin.set_drive_folders(app_conn, ["gone"]) is True


# Over HTTP


@pytest.mark.usefixtures("aditi_is_admin")
async def test_admin_lists_and_chooses_folders_over_http(
    client: httpx.AsyncClient,
    admin_conn: AsyncConnection,
    clean_folders: None,
) -> None:
    await apply_folder_choice(admin_conn, TENANT, offline_drive(), FOLDERS)
    await sign_in(client, admin_conn, ADITI)
    r = await client.put("/admin/drive/folders", json={"folder_ids": ["fest"]})
    assert r.status_code == 200 and r.json() == {"queued": True}
    folders = (await client.get("/admin/drive/folders")).json()
    assert [f["folder_id"] for f in folders if f["chosen"]] == ["fest"]

    await sign_in(client, admin_conn, RAHUL)
    assert (await client.get("/admin/drive/folders")).status_code == 403
    r = await client.put("/admin/drive/folders", json={"folder_ids": []})
    assert r.status_code == 403
