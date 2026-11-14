import asyncio
import logging
import secrets
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from tessera.config import get_settings
from tessera.connectors.notion import TOKEN_URL
from tessera.dev.oauth import ENV_FILE, LoginError, set_env_value, wait_for_redirect

log = logging.getLogger("tessera.notion_install")

AUTH_URL = "https://api.notion.com/v1/oauth/authorize"
# Must match the redirect URI registered on the Notion connection exactly.
REDIRECT_URI = "http://localhost:8000/auth/notion/callback"
CALLBACK_PATH = urlsplit(REDIRECT_URI).path
REFRESH_TOKEN_KEY = "TESSERA_NOTION_REFRESH_TOKEN"
WORKSPACE_KEY = "TESSERA_NOTION_WORKSPACE_ID"


def authorization_url(client_id: str, state: str) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "owner": "user",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(
    client: httpx.AsyncClient, code: str, client_id: str, client_secret: str
) -> dict[str, Any]:
    r = await client.post(
        TOKEN_URL,
        auth=(client_id, client_secret),
        json={"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI},
    )
    if r.is_error:
        raise LoginError(f"token exchange failed: {r.status_code} {r.json().get('error')}")
    token = r.json()
    if "refresh_token" not in token:
        raise LoginError("notion returned no refresh token")
    return token


async def install() -> None:
    """Connect the admin's Notion so the crawl can read the pages they pick (decision 0006)."""
    settings = get_settings()
    if not (settings.notion_client_id and settings.notion_client_secret):
        raise LoginError(
            "set TESSERA_NOTION_CLIENT_ID and TESSERA_NOTION_CLIENT_SECRET in backend/.env"
        )
    state = secrets.token_urlsafe(32)
    log.info(
        "Open this link as the workspace admin and pick the pages Tessera should index:\n\n%s\n",
        authorization_url(settings.notion_client_id, state),
    )
    params = await wait_for_redirect(
        state, CALLBACK_PATH, "Tessera can index the pages you picked. You can close this tab."
    )
    async with httpx.AsyncClient(timeout=10) as client:
        token = await exchange_code(
            client,
            params["code"],
            settings.notion_client_id,
            settings.notion_client_secret.get_secret_value(),
        )
    set_env_value(ENV_FILE, REFRESH_TOKEN_KEY, token["refresh_token"])
    # Member logins are checked against this, since a member can sign in to any workspace.
    set_env_value(ENV_FILE, WORKSPACE_KEY, token["workspace_id"])
    log.info("Saved the crawl's refresh token for workspace %r", token.get("workspace_name"))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        asyncio.run(install())
    except LoginError as exc:
        log.error("Install failed: %s", exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
