import json
from typing import Any

import httpx
import pytest
from mcp_types import CallToolResult, TextContent

from tessera.connectors import notion
from tessera.connectors.base import SourcePrincipal
from tessera.connectors.notion import Access, Notion, fetch_access

ROSTER = "page-roster"
TREASURER = "page-treasurer"


def _result(text: str, is_error: bool) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=is_error)


def test_successful_fetch_opens_the_page() -> None:
    assert fetch_access(_result('{"title": "Volunteer roster"}', is_error=False)) is Access.OPEN


def test_not_found_is_a_denial() -> None:
    error = json.dumps({"name": "APIResponseError", "code": "object_not_found"})
    assert fetch_access(_result(error, is_error=True)) is Access.DENIED


def test_rate_limit_grants_nothing() -> None:
    error = json.dumps({"code": "rate_limited", "retry_after_seconds": 2})
    assert fetch_access(_result(error, is_error=True)) is Access.ERROR


def test_unreadable_error_grants_nothing() -> None:
    assert fetch_access(_result("upstream timeout", is_error=True)) is Access.ERROR


def _page(page_id: str, title: str) -> dict[str, Any]:
    return {
        "id": page_id,
        "url": f"https://notion.so/{page_id}",
        "last_edited_time": "2026-11-12T04:45:00.000Z",
        "properties": {"title": {"type": "title", "title": [{"plain_text": title}]}},
    }


def _paragraph(block_id: str, text: str, has_children: bool = False) -> dict[str, Any]:
    return {
        "id": block_id,
        "type": "paragraph",
        "has_children": has_children,
        "paragraph": {"rich_text": [{"plain_text": text}]},
    }


BLOCKS = {
    ROSTER: [
        _paragraph("b1", "Volunteer desk: Meher and Kabir", has_children=True),
        {"id": "b2", "type": "child_page", "has_children": True, "child_page": {"title": "Sub"}},
    ],
    "b1": [_paragraph("b3", "8 am to 2 pm")],
    TREASURER: [_paragraph("b4", "Sponsor money arrives on the 5th")],
}


def _fake_notion(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/v1/search":
        pages = [_page(ROSTER, "Volunteer roster"), _page(TREASURER, "Treasurer notes")]
        return httpx.Response(200, json={"results": pages, "has_more": False})
    block_id = request.url.path.split("/")[3]
    return httpx.Response(200, json={"results": BLOCKS[block_id], "has_more": False})


async def _crawl(
    monkeypatch: pytest.MonkeyPatch, access: dict[str, dict[str, Access]]
) -> dict[str, Any]:
    async def fake_check(token: str, page_ids: list[str]) -> tuple[dict[str, Access], list]:
        return access[token], []

    monkeypatch.setattr(notion, "check_pages", fake_check)
    async with httpx.AsyncClient(transport=httpx.MockTransport(_fake_notion)) as client:
        source = Notion(client, "install", {"aditi@x.com": "aditi", "rahul@x.com": "rahul"})
        return {doc.external_id: doc async for doc in source.crawl()}


async def test_page_is_granted_only_to_members_whose_fetch_opened_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    docs = await _crawl(
        monkeypatch,
        {
            "aditi": {ROSTER: Access.OPEN, TREASURER: Access.OPEN},
            "rahul": {ROSTER: Access.DENIED, TREASURER: Access.OPEN},
        },
    )
    assert docs[ROSTER].acl == (SourcePrincipal("user", "aditi@x.com"),)
    assert set(docs[TREASURER].acl) == {
        SourcePrincipal("user", "aditi@x.com"),
        SourcePrincipal("user", "rahul@x.com"),
    }


async def test_failed_fetch_leaves_the_page_without_grants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    docs = await _crawl(
        monkeypatch,
        {
            "aditi": {ROSTER: Access.ERROR, TREASURER: Access.DENIED},
            "rahul": {ROSTER: Access.ERROR, TREASURER: Access.DENIED},
        },
    )
    assert docs[ROSTER].acl == ()
    assert docs[TREASURER].acl == ()


async def test_page_text_includes_nested_blocks_but_not_child_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    docs = await _crawl(
        monkeypatch,
        {"aditi": dict.fromkeys([ROSTER, TREASURER], Access.OPEN), "rahul": {}},
    )
    assert docs[ROSTER].text == "Volunteer desk: Meher and Kabir\n8 am to 2 pm"
    assert docs[ROSTER].title == "Volunteer roster"
