import httpx

from tessera.connectors.base import SourcePrincipal
from tessera.connectors.google_drive import GoogleDrive, principals_from_permissions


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
