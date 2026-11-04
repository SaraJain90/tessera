from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TESSERA_", extra="ignore")

    # Each process gets only the URL it needs, so the API never holds the owner password.
    database_url: str | None = None
    admin_database_url: str | None = None

    # Trusts an X-Dev-User email header. Local development only, replaced by Google sign-in in
    # week 3.
    dev_auth: bool = False
    dev_tenant_id: str = "00000000-0000-0000-0000-000000000001"

    max_event_attempts: int = 5


@lru_cache
def get_settings() -> Settings:
    return Settings()
