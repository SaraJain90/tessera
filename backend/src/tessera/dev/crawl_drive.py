import asyncio
import logging

import httpx
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import get_settings
from tessera.connectors.google_drive import GoogleDrive
from tessera.dev.drive_users import DRIVE_TENANT
from tessera.retrieval.embedder import Embedder
from tessera.worker.index import full_crawl

log = logging.getLogger("tessera.crawl_drive")


async def crawl() -> None:
    settings = get_settings()
    if not (
        settings.admin_database_url
        and settings.google_client_id
        and settings.google_client_secret
        and settings.google_refresh_token
    ):
        raise SystemExit("database URL or Google settings missing, see backend/.env")
    async with (
        httpx.AsyncClient(timeout=30) as client,
        await AsyncConnection.connect(
            settings.admin_database_url, row_factory=dict_row, autocommit=True
        ) as conn,
    ):
        drive = GoogleDrive(
            client,
            settings.google_client_id,
            settings.google_client_secret.get_secret_value(),
            settings.google_refresh_token.get_secret_value(),
        )
        saved, removed = await full_crawl(conn, drive, Embedder(), DRIVE_TENANT)
    log.info("saved %d docs, marked %d as deleted", saved, removed)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(crawl())
