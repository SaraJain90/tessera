import asyncio
import json
import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from mcp_types import CallToolResult, TextContent
from pydantic import SecretStr

from tessera.config import get_settings
from tessera.connectors.notion import MCP_URL
from tessera.dev.oauth import ENV_FILE, LoginError, set_env_value, wait_for_redirect

log = logging.getLogger("tessera.notion_login")

REDIRECT_URI = "http://localhost:8000/auth/notion/mcp/callback"
CALLBACK_PATH = urlsplit(REDIRECT_URI).path
CLIENT_KEY = "TESSERA_NOTION_MCP_CLIENT"
TOKENS_KEY = "TESSERA_NOTION_MCP_TOKENS"

# Public client: Notion MCP registers it on first use and PKCE replaces a client secret.
CLIENT_METADATA = OAuthClientMetadata(
    client_name="Tessera",
    redirect_uris=[REDIRECT_URI],
    token_endpoint_auth_method="none",
)


class BrowserLogin:
    """One member's sign-in. Tokens stay in memory until we know whose they are."""

    def __init__(self, client_info: OAuthClientInformationFull | None) -> None:
        self.client_info = client_info
        self.tokens: OAuthToken | None = None
        self._state = ""

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client_info

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client_info = client_info

    async def open_browser(self, authorization_url: str) -> None:
        self._state = parse_qs(urlsplit(authorization_url).query)["state"][0]
        log.info(
            "Open this link and sign in as the member connecting Notion:\n\n%s\n", authorization_url
        )

    async def wait_for_callback(self) -> AuthorizationCodeResult:
        params = await wait_for_redirect(
            self._state,
            CALLBACK_PATH,
            "Tessera can check your Notion access. You can close this tab.",
        )
        # iss is required: Notion advertises it, and the SDK rejects a redirect without it.
        return AuthorizationCodeResult(
            code=params["code"], state=params["state"], iss=params.get("iss")
        )


def member_identity(result: CallToolResult) -> tuple[str, dict[str, str]]:
    """The signed-in member's email and the workspace their token is for."""
    if result.is_error:
        raise LoginError("notion-get-self failed")
    payload: Any = result.structured_content
    if not isinstance(payload, dict):
        text = next((c.text for c in result.content if isinstance(c, TextContent)), "{}")
        payload = json.loads(text)
    # Shaped like {"user": {...}, "workspace": {...}}. The user follows Notion's user object,
    # where a person's email sits under "person".
    user = payload.get("user", {})
    email = user.get("email") or user.get("person", {}).get("email")
    if not email:
        raise LoginError(f"notion-get-self returned no email, user has only {sorted(user)}")
    return email.lower(), payload.get("workspace", {})


def check_workspace(workspace: dict[str, str], installed_id: str) -> None:
    """A token for another workspace would deny every page, so refuse it at login."""
    if workspace.get("id", "").replace("-", "") != installed_id.replace("-", ""):
        raise LoginError(
            f"signed in to {workspace.get('name')!r}, not the workspace Tessera is installed in. "
            "Pick that workspace on the Notion consent screen"
        )


def with_token(tokens: dict[str, SecretStr], email: str, refresh_token: str) -> str:
    """The new TESSERA_NOTION_MCP_TOKENS value: other members kept, this member replaced."""
    merged = {e: t.get_secret_value() for e, t in tokens.items()} | {email: refresh_token}
    # Single quotes keep the JSON literal when the .env file is parsed.
    return "'" + json.dumps(merged, sort_keys=True, separators=(",", ":")) + "'"


async def login() -> None:
    settings = get_settings()
    if not settings.notion_workspace_id:
        raise LoginError("no Notion install yet, run `make notion-install` as the admin first")
    client_info = (
        OAuthClientInformationFull.model_validate_json(settings.notion_mcp_client)
        if settings.notion_mcp_client
        else None
    )
    browser = BrowserLogin(client_info)
    provider = OAuthClientProvider(
        server_url=MCP_URL,
        client_metadata=CLIENT_METADATA,
        storage=browser,
        redirect_handler=browser.open_browser,
        callback_handler=browser.wait_for_callback,
    )
    async with (
        httpx2.AsyncClient(auth=provider, timeout=httpx2.Timeout(30, read=300)) as http,
        Client(streamable_http_client(MCP_URL, http_client=http)) as client,
    ):
        get_self = await client.call_tool("notion-get-self", {})
    # Parsed outside the session, which would wrap a LoginError in an exception group.
    email, workspace = member_identity(get_self)
    check_workspace(workspace, settings.notion_workspace_id)

    if browser.tokens is None or not browser.tokens.refresh_token:
        raise LoginError("notion returned no refresh token")
    if browser.client_info is not None and client_info is None:
        set_env_value(ENV_FILE, CLIENT_KEY, "'" + browser.client_info.model_dump_json() + "'")
    set_env_value(
        ENV_FILE,
        TOKENS_KEY,
        with_token(settings.notion_mcp_tokens, email, browser.tokens.refresh_token),
    )
    log.info("Saved a Notion MCP refresh token for %s in %r", email, workspace.get("name"))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    try:
        asyncio.run(login())
    except LoginError as exc:
        log.error("Login failed: %s", exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
