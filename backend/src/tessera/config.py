from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TESSERA_", extra="ignore")

    # Each process gets only the URL it needs, so the API never holds the owner password.
    database_url: str | None = None
    admin_database_url: str | None = None

    # One community per deployment for now (docs/decisions/0009).
    tenant_id: str = "00000000-0000-0000-0000-000000000001"
    # Comma separated, most preferred first. Empty means only tenant_id (auth/communities.py).
    tenant_ids: str = ""

    # Also trusts an X-Dev-User email header, for tests and scripts. Never on in production.
    dev_auth: bool = False

    # Sign-in is its own OAuth client, separate from the admin's Drive crawl below.
    signin_client_id: str | None = None
    signin_client_secret: SecretStr | None = None
    # The browser reaches the API through the Next.js proxy, so Google returns there.
    signin_redirect_uri: str = "http://localhost:3000/api/auth/google/callback"

    max_event_attempts: int = 5

    # The Drive crawl runs as the admin who connected Drive (docs/plan.md, Aditi in dev).
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_refresh_token: SecretStr | None = None

    # The Notion crawl reads the pages the admin picked at install (docs/decisions/0006).
    notion_client_id: str | None = None
    notion_client_secret: SecretStr | None = None
    notion_refresh_token: SecretStr | None = None
    notion_workspace_id: str | None = None

    # Each member's Notion MCP refresh token, keyed by email. The client is registered once.
    # TODO(week 3): move to the database, encrypted, when members connect from the UI.
    notion_mcp_client: str | None = None
    notion_mcp_tokens: dict[str, SecretStr] = {}

    # Server-side sync (docs/decisions/0013). Only the worker needs these.
    # The community the server crawls Drive and Notion into. Unset: no scheduled sync.
    sync_tenant_id: str | None = None
    # Minutes between scheduled syncs of each source. 0 turns the schedule off, "Sync now" stays.
    sync_interval_minutes: int = 60
    # Fernet key for connector_secrets. Losing it means reconnecting every login.
    secrets_key: SecretStr | None = None

    # Connecting sources from the site (docs/decisions/0016). The API gets only the public key, so
    # it can lock a new login but never read one. Only the worker gets the private key.
    # Generate both with `python -m tessera.dev.connect_keys`.
    connect_public_key: str | None = None
    # Most Google Docs one community's Drive sync reads, newest first. Keeps a small server
    # responsive when someone connects a big Drive. Choosing folders is how to pick others.
    drive_document_limit: int = 500
    connect_private_key: SecretStr | None = None

    groq_api_key: SecretStr | None = None
    groq_model: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
