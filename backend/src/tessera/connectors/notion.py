import json
import time
from collections.abc import AsyncIterator
from datetime import datetime
from enum import StrEnum
from typing import Any

import httpx
import httpx2
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp_types import CallToolResult, TextContent

from tessera.connectors.base import SourceDocument, SourcePrincipal

API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
TOKEN_URL = "https://api.notion.com/v1/oauth/token"
MCP_URL = "https://mcp.notion.com/mcp"
MCP_TOKEN_URL = "https://mcp.notion.com/token"
# Search returns child pages on their own, so their blocks are not read twice.
SEPARATE_PAGES = {"child_page", "child_database"}


class Access(StrEnum):
    OPEN = "open"
    DENIED = "denied"
    ERROR = "error"


def fetch_access(result: CallToolResult) -> Access:
    """Only a successful fetch grants. Not found is a denial, any other failure an error."""
    if not result.is_error:
        return Access.OPEN
    text = next((c.text for c in result.content if isinstance(c, TextContent)), "")
    try:
        error = json.loads(text)
    except json.JSONDecodeError:
        return Access.ERROR
    if isinstance(error, dict) and error.get("code") == "object_not_found":
        return Access.DENIED
    return Access.ERROR


async def check_pages(
    access_token: str, page_ids: list[str]
) -> tuple[dict[str, Access], list[float]]:
    """Fetch each page as one member through Notion MCP (docs/decisions/0006).

    Returns the access per page and the seconds each completed fetch took.
    """
    access = dict.fromkeys(page_ids, Access.ERROR)
    seconds: list[float] = []
    headers = {"Authorization": f"Bearer {access_token}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=60)) as http,
        Client(streamable_http_client(MCP_URL, http_client=http)) as mcp,
    ):
        for page_id in page_ids:
            started = time.perf_counter()
            try:
                result = await mcp.call_tool("notion-fetch", {"id": page_id})
            except MCPError:
                continue
            seconds.append(time.perf_counter() - started)
            access[page_id] = fetch_access(result)
    return access, seconds


async def refresh_install_token(
    client: httpx.AsyncClient, client_id: str, client_secret: str, refresh_token: str
) -> tuple[str, str]:
    """A fresh access token for the admin's install, and the rotated refresh token."""
    r = await client.post(
        TOKEN_URL,
        auth=(client_id, client_secret),
        json={"grant_type": "refresh_token", "refresh_token": refresh_token},
    )
    r.raise_for_status()
    token = r.json()
    return token["access_token"], token["refresh_token"]


async def refresh_member_token(
    client: httpx.AsyncClient, client_id: str, refresh_token: str
) -> tuple[str, str]:
    """A fresh MCP access token, and the refresh token to keep, which Notion may rotate."""
    r = await client.post(
        MCP_TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "resource": MCP_URL,
        },
    )
    r.raise_for_status()
    token = r.json()
    return token["access_token"], token.get("refresh_token", refresh_token)


def page_title(page: dict[str, Any]) -> str:
    for prop in page.get("properties", {}).values():
        if prop.get("type") == "title":
            return "".join(t.get("plain_text", "") for t in prop["title"]) or "(untitled)"
    return "(untitled)"


def block_text(block: dict[str, Any]) -> str:
    rich_text = block.get(block["type"], {}).get("rich_text", [])
    return "".join(t.get("plain_text", "") for t in rich_text)


class Notion:
    """Content from the admin's install, access from each member's MCP token (0006)."""

    source = "notion"

    def __init__(
        self, client: httpx.AsyncClient, install_token: str, member_tokens: dict[str, str]
    ) -> None:
        """`member_tokens` maps each connected member's email to a fresh MCP access token."""
        self._client = client
        self._headers = {
            "Authorization": f"Bearer {install_token}",
            "Notion-Version": NOTION_VERSION,
        }
        self._member_tokens = member_tokens

    async def pages(self) -> dict[str, dict[str, Any]]:
        """Every page the admin picked at install, by id."""
        body: dict[str, Any] = {"filter": {"property": "object", "value": "page"}, "page_size": 100}
        found: dict[str, dict[str, Any]] = {}
        while True:
            r = await self._client.post(f"{API}/search", json=body, headers=self._headers)
            r.raise_for_status()
            data = r.json()
            found |= {p["id"]: p for p in data["results"]}
            if not data.get("has_more"):
                return found
            body["start_cursor"] = data["next_cursor"]

    async def crawl(self) -> AsyncIterator[SourceDocument]:
        pages = await self.pages()
        page_ids = sorted(pages)
        can_open = {
            email: (await check_pages(token, page_ids))[0]
            for email, token in self._member_tokens.items()
        }
        for page_id in page_ids:
            page = pages[page_id]
            yield SourceDocument(
                source="notion",
                external_id=page_id,
                title=page_title(page),
                url=page.get("url"),
                text=await self._page_text(page_id),
                updated_at=datetime.fromisoformat(page["last_edited_time"]),
                acl=tuple(
                    SourcePrincipal("user", email)
                    for email, access in can_open.items()
                    if access.get(page_id) is Access.OPEN
                ),
            )

    async def _page_text(self, block_id: str) -> str:
        lines: list[str] = []
        params: dict[str, Any] = {"page_size": 100}
        while True:
            r = await self._client.get(
                f"{API}/blocks/{block_id}/children", params=params, headers=self._headers
            )
            r.raise_for_status()
            data = r.json()
            for block in data["results"]:
                if block["type"] in SEPARATE_PAGES:
                    continue
                if text := block_text(block):
                    lines.append(text)
                if block.get("has_children"):
                    lines.append(await self._page_text(block["id"]))
            if not data.get("has_more"):
                return "\n".join(line for line in lines if line)
            params["start_cursor"] = data["next_cursor"]
