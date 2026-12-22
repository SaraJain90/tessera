from typing import Any

import httpx
import pytest

from tessera.connectors.base import SourcePrincipal
from tessera.connectors.google_drive import (
    DriveFolder,
    GoogleDrive,
    folders_within,
    principals_from_permissions,
)


def test_link_sharing_maps_to_link_not_anyone() -> None:
    acl = principals_from_permissions([{"type": "anyone", "allowFileDiscovery": False}])
    assert acl == (SourcePrincipal("link"),)


def test_doc_public_on_the_web_maps_to_anyone() -> None:
    acl = principals_from_permissions([{"type": "anyone", "allowFileDiscovery": True}])
    assert acl == (SourcePrincipal("anyone"),)


def test_user_emails_are_lowercased_and_deleted_accounts_dropped() -> None:
    acl = principals_from_permissions(
        [
            {"type": "user", "emailAddress": "Rahul@Gmail.com"},
            {"type": "user", "emailAddress": "gone@gmail.com", "deleted": True},
        ]
    )
    assert acl == (SourcePrincipal("user", "rahul@gmail.com"),)


def test_unknown_permission_type_grants_nothing() -> None:
    assert principals_from_permissions([{"type": "audience", "emailAddress": "x@y.com"}]) == ()


async def test_crawl_follows_pages_and_exports_text() -> None:
    pages = {
        None: {"nextPageToken": "p2", "files": [file("a", "Budget")]},
        "p2": {"files": [file("b", "Schedule")]},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer t"
        if request.url.path.endswith("/export"):
            return httpx.Response(200, text="﻿hello")
        return httpx.Response(200, json=pages[request.url.params.get("pageToken")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        docs = [d async for d in GoogleDrive(client, "id", "secret", "refresh").crawl()]

    assert [d.title for d in docs] == ["Budget", "Schedule"]
    assert docs[0].text == "hello"
    assert docs[0].acl == (SourcePrincipal("user", "aditi@gmail.com"),)


def file(file_id: str, name: str) -> dict:
    return {
        "id": file_id,
        "name": name,
        "modifiedTime": "2026-11-09T10:00:00.000Z",
        "parents": ["folder-1"],
        "permissions": [{"type": "user", "emailAddress": "aditi@gmail.com"}],
    }


# Folder choice (docs/decisions/0014)


def test_a_chosen_folder_includes_every_folder_inside_it() -> None:
    tree = {"club": (), "events": ("club",), "fest": ("events",), "private": ()}
    assert folders_within({"club"}, tree) == {"club", "events", "fest"}


def test_a_folder_with_two_parents_is_inside_either() -> None:
    tree = {"a": (), "b": (), "shared": ("a", "b")}
    assert folders_within({"b"}, tree) == {"b", "shared"}


def test_a_folder_cycle_does_not_loop_forever() -> None:
    assert folders_within({"x"}, {"x": ("y",), "y": ("x",)}) == {"x", "y"}


async def test_list_folders_follows_pages() -> None:
    pages = {
        None: {"nextPageToken": "p2", "files": [{"id": "f1", "name": "Club", "parents": ["r"]}]},
        "p2": {"files": [{"id": "f2", "name": "Events", "parents": ["f1"]}]},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        assert "vnd.google-apps.folder" in request.url.params["q"]
        return httpx.Response(200, json=pages[request.url.params.get("pageToken")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await GoogleDrive(client, "id", "secret", "refresh").list_folders()

    assert found == [DriveFolder("f1", "Club", ("r",)), DriveFolder("f2", "Events", ("f1",))]


async def test_a_doc_outside_the_chosen_folders_is_skipped_before_its_text_is_read() -> None:
    exported: list[str] = []
    inside = {**file("a", "Budget"), "parents": ["events"]}
    outside = {**file("b", "Diary"), "parents": ["private"]}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        if request.url.path.endswith("/export"):
            exported.append(request.url.path.split("/")[-2])
            return httpx.Response(200, text="text")
        return httpx.Response(200, json={"files": [inside, outside]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        drive = GoogleDrive(client, "id", "secret", "refresh")
        drive.only_in = {"club", "events"}
        docs = [d async for d in drive.crawl()]

    assert [d.title for d in docs] == ["Budget"]
    assert exported == ["a"]


# The per-community limit (docs/decisions/0016)


def limit_handler(count: int) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        if request.url.path.endswith("/export"):
            return httpx.Response(200, text="text")
        assert request.url.params["orderBy"] == "modifiedTime desc"
        return httpx.Response(
            200, json={"files": [file(f"d{i}", f"Doc {i}") for i in range(count)]}
        )

    return handler


@pytest.mark.parametrize(("count", "capped"), [(3, True), (2, False)])
async def test_a_drive_over_the_limit_reads_the_newest_and_says_so(
    count: int, capped: bool
) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(limit_handler(count))) as client:
        drive = GoogleDrive(client, "id", "secret", "refresh")
        drive.limit = 2
        docs = [d async for d in drive.crawl()]

    assert [d.title for d in docs] == ["Doc 0", "Doc 1"]
    assert drive.capped is capped
    assert bool(drive.notices) is capped
    if capped:
        assert "more than 2 Google Docs" in drive.notices[0]
