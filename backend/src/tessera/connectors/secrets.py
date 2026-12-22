"""Connector logins kept by the server, encrypted (docs/decisions/0013).

Notion rotates refresh tokens on every use and invalidates the old one, so whoever refreshes must
save the new token before doing anything else. On the server that's the worker, so the tokens live
in the database, not in an .env file. Only the owner role can read connector_secrets, and only the
worker has the key.
"""

import json
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from psycopg import AsyncConnection
from pydantic import SecretStr

GOOGLE_REFRESH = "google_refresh_token"
# A JSON object of client_id and refresh_token, from connecting Drive on the site
# (docs/decisions/0016). Takes the place of GOOGLE_REFRESH, which always used the env's client.
GOOGLE_LOGIN = "google_login"
NOTION_INSTALL = "notion_install_refresh_token"
# A JSON object of member email -> MCP refresh token.
NOTION_MEMBERS = "notion_member_refresh_tokens"


class SecretsUnavailable(Exception):
    """No key configured, or a stored value can't be decrypted with this key."""


class SecretStore:
    def __init__(self, conn: AsyncConnection, tenant_id: UUID, key: SecretStr | None) -> None:
        if key is None:
            raise SecretsUnavailable("TESSERA_SECRETS_KEY is not set")
        self._conn = conn
        self._tenant = tenant_id
        self._fernet = Fernet(key.get_secret_value().encode())

    async def get(self, name: str) -> str | None:
        cur = await self._conn.execute(
            "SELECT value FROM connector_secrets WHERE tenant_id = %s AND name = %s",
            (self._tenant, name),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        try:
            return self._fernet.decrypt(bytes(row["value"])).decode()
        except InvalidToken as e:
            raise SecretsUnavailable(f"{name} was saved with a different key") from e

    async def put(self, name: str, value: str) -> None:
        await self._conn.execute(
            "INSERT INTO connector_secrets (tenant_id, name, value) VALUES (%s, %s, %s) "
            "ON CONFLICT (tenant_id, name) "
            "DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
            (self._tenant, name, self._fernet.encrypt(value.encode())),
        )

    async def get_or_import(self, name: str, from_env: str | None) -> str | None:
        """The stored value. The first time, the one from the environment, saved for next time.

        After that the environment value is ignored: it's likely stale, since rotation replaced it.
        """
        stored = await self.get(name)
        if stored is None and from_env:
            await self.put(name, from_env)
            return from_env
        return stored

    async def get_members(self, from_env: dict[str, SecretStr]) -> dict[str, str]:
        imported = json.dumps({e: t.get_secret_value() for e, t in from_env.items()})
        raw = await self.get_or_import(NOTION_MEMBERS, imported if from_env else None)
        return json.loads(raw) if raw else {}

    async def put_members(self, tokens: dict[str, str]) -> None:
        await self.put(NOTION_MEMBERS, json.dumps(tokens))
