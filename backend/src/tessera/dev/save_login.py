"""Replace one saved login after reconnecting it (docs/decisions/0013).

Run in the worker container, after putting the new value in backend/.env.sync:
  python -m tessera.dev.save_login google
  python -m tessera.dev.save_login notion-install
  python -m tessera.dev.save_login notion-member rehaan@gmail.com
Only that login changes. Other members' saved Notion logins stay as the worker last rotated them.
"""

import asyncio
import sys
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import Settings, get_settings
from tessera.connectors.secrets import GOOGLE_REFRESH, NOTION_INSTALL, SecretStore

USAGE = "usage: save_login google | notion-install | notion-member EMAIL"


async def save(store: SecretStore, settings: Settings, what: str, email: str | None) -> str:
    if what == "google" and settings.google_refresh_token:
        await store.put(GOOGLE_REFRESH, settings.google_refresh_token.get_secret_value())
        return "Google Drive"
    if what == "notion-install" and settings.notion_refresh_token:
        await store.put(NOTION_INSTALL, settings.notion_refresh_token.get_secret_value())
        return "the Notion install"
    if what == "notion-member" and email:
        fresh = {e.lower(): t for e, t in settings.notion_mcp_tokens.items()}
        if email.lower() not in fresh:
            raise SystemExit(f"no Notion login for {email} in TESSERA_NOTION_MCP_TOKENS")
        members = await store.get_members({})
        members[email.lower()] = fresh[email.lower()].get_secret_value()
        await store.put_members(members)
        return f"{email}'s Notion login"
    raise SystemExit(USAGE)


async def _main(what: str, email: str | None) -> None:
    settings = get_settings()
    if not (settings.admin_database_url and settings.sync_tenant_id):
        raise SystemExit("run this in the worker container, with backend/.env.sync in place")
    async with await AsyncConnection.connect(
        settings.admin_database_url, row_factory=dict_row, autocommit=True
    ) as conn:
        store = SecretStore(conn, UUID(settings.sync_tenant_id), settings.secrets_key)
        print(f"Saved {await save(store, settings, what, email)}. The next sync uses it.")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(USAGE)
    asyncio.run(_main(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None))
