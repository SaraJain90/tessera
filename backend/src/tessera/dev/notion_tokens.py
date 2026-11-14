import json
import logging

import httpx
from pydantic import SecretStr

from tessera.config import get_settings
from tessera.connectors.notion import refresh_install_token, refresh_member_token
from tessera.dev.notion_install import REFRESH_TOKEN_KEY
from tessera.dev.notion_login import TOKENS_KEY, with_token
from tessera.dev.oauth import ENV_FILE, set_env_value

log = logging.getLogger("tessera.notion_tokens")


async def install_token(client: httpx.AsyncClient) -> str:
    """A fresh access token for the admin's install."""
    settings = get_settings()
    if not (
        settings.notion_refresh_token
        and settings.notion_client_id
        and settings.notion_client_secret
    ):
        raise SystemExit("no Notion install yet, run `make notion-install` as the admin")
    access, refresh = await refresh_install_token(
        client,
        settings.notion_client_id,
        settings.notion_client_secret.get_secret_value(),
        settings.notion_refresh_token.get_secret_value(),
    )
    # Notion has already invalidated the old refresh token, so losing this one means reinstalling.
    set_env_value(ENV_FILE, REFRESH_TOKEN_KEY, refresh)
    return access


async def member_tokens(client: httpx.AsyncClient) -> dict[str, str]:
    """A fresh MCP access token per connected member. Expired logins are left out."""
    settings = get_settings()
    if not (settings.notion_mcp_client and settings.notion_mcp_tokens):
        raise SystemExit("no members connected, run `make notion-login` for each member")
    client_id = json.loads(settings.notion_mcp_client)["client_id"]
    # A working copy, so saving one member's rotated token never restores another's old one.
    saved = dict(settings.notion_mcp_tokens)
    fresh: dict[str, str] = {}
    for email in sorted(saved):
        try:
            access, refresh = await refresh_member_token(
                client, client_id, saved[email].get_secret_value()
            )
        except httpx.HTTPStatusError:
            log.warning("%s's Notion login expired, run `make notion-login` again", email)
            continue
        set_env_value(ENV_FILE, TOKENS_KEY, with_token(saved, email, refresh))
        saved[email] = SecretStr(refresh)
        fresh[email] = access
    return fresh
