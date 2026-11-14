import asyncio
import json
import logging
import statistics
import time
from enum import StrEnum
from typing import Any

import httpx
import httpx2
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp_types import CallToolResult, TextContent
from pydantic import SecretStr

from tessera.config import get_settings
from tessera.dev.notion_install import REFRESH_TOKEN_KEY
from tessera.dev.notion_install import TOKEN_URL as INSTALL_TOKEN_URL
from tessera.dev.notion_login import MCP_URL, TOKENS_KEY, with_token
from tessera.dev.oauth import ENV_FILE, set_env_value

log = logging.getLogger("tessera.notion_access")

API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
MCP_TOKEN_URL = "https://mcp.notion.com/token"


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


def p50_p95(seconds: list[float]) -> tuple[float, float]:
    cuts = statistics.quantiles(seconds, n=20, method="inclusive")
    return cuts[9], cuts[18]


def page_title(page: dict[str, Any]) -> str:
    for prop in page.get("properties", {}).values():
        if prop.get("type") == "title":
            return "".join(t.get("plain_text", "") for t in prop["title"]) or "(untitled)"
    return "(untitled)"


async def install_access_token(client: httpx.AsyncClient) -> str:
    """A fresh access token for the admin's install. The rotated refresh token is saved first."""
    settings = get_settings()
    if not (
        settings.notion_refresh_token
        and settings.notion_client_id
        and settings.notion_client_secret
    ):
        raise SystemExit("no Notion install yet, run `make notion-install` as the admin")
    r = await client.post(
        INSTALL_TOKEN_URL,
        auth=(settings.notion_client_id, settings.notion_client_secret.get_secret_value()),
        json={
            "grant_type": "refresh_token",
            "refresh_token": settings.notion_refresh_token.get_secret_value(),
        },
    )
    r.raise_for_status()
    token = r.json()
    # Notion invalidates the old refresh token now, so losing the new one means reinstalling.
    set_env_value(ENV_FILE, REFRESH_TOKEN_KEY, token["refresh_token"])
    return token["access_token"]


async def indexed_pages(client: httpx.AsyncClient, access_token: str) -> dict[str, str]:
    """Page id to title, for every page the admin picked at install."""
    headers = {"Authorization": f"Bearer {access_token}", "Notion-Version": NOTION_VERSION}
    body: dict[str, Any] = {"filter": {"property": "object", "value": "page"}, "page_size": 100}
    found: dict[str, str] = {}
    while True:
        r = await client.post(f"{API}/search", json=body, headers=headers)
        r.raise_for_status()
        data = r.json()
        found |= {p["id"]: page_title(p) for p in data["results"]}
        if not data.get("has_more"):
            return found
        body["start_cursor"] = data["next_cursor"]


async def member_access_token(
    client: httpx.AsyncClient, client_id: str, refresh_token: str
) -> tuple[str, str]:
    """A fresh MCP access token and the refresh token to keep, which Notion may rotate."""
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


async def check_pages(
    access_token: str, page_ids: list[str]
) -> tuple[dict[str, Access], list[float]]:
    """Fetch each page as the member. Returns the access per page and each fetch's seconds."""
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


async def report() -> None:
    settings = get_settings()
    if not (settings.notion_mcp_client and settings.notion_mcp_tokens):
        raise SystemExit("no members connected, run `make notion-login` for each member")
    client_id = json.loads(settings.notion_mcp_client)["client_id"]
    tokens = dict(settings.notion_mcp_tokens)

    async with httpx.AsyncClient(timeout=20) as client:
        pages = await indexed_pages(client, await install_access_token(client))
        page_ids = sorted(pages, key=lambda p: pages[p])
        table: dict[str, dict[str, Access]] = {}
        seconds: list[float] = []
        for email in sorted(tokens):
            try:
                access_token, refresh_token = await member_access_token(
                    client, client_id, tokens[email].get_secret_value()
                )
            except httpx.HTTPStatusError:
                log.warning("%s's Notion login expired, run `make notion-login` again", email)
                table[email] = dict.fromkeys(page_ids, Access.ERROR)
                continue
            set_env_value(ENV_FILE, TOKENS_KEY, with_token(tokens, email, refresh_token))
            tokens[email] = SecretStr(refresh_token)
            table[email], member_seconds = await check_pages(access_token, page_ids)
            seconds += member_seconds

    members = sorted(table)
    log.info("%-30s %s", "page", "  ".join(e.split("@")[0][:14].ljust(14) for e in members))
    for page_id in page_ids:
        row = "  ".join(table[e][page_id].value.ljust(14) for e in members)
        log.info("%-30s %s", pages[page_id][:30], row)
    if len(seconds) >= 2:
        p50, p95 = p50_p95(seconds)
        log.info("\n%d fetches, p50 %.0f ms, p95 %.0f ms", len(seconds), p50 * 1000, p95 * 1000)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    asyncio.run(report())
