import asyncio
import logging

import httpx
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import get_settings
from tessera.connectors.notion import Notion
from tessera.dev.drive_users import DRIVE_TENANT
from tessera.dev.notion_tokens import install_token, member_tokens
from tessera.retrieval.embedder import Embedder
from tessera.worker.index import full_crawl

log = logging.getLogger("tessera.crawl_notion")


async def crawl() -> None:
    settings = get_settings()
    if not settings.admin_database_url:
        raise SystemExit("TESSERA_ADMIN_DATABASE_URL is not set")
    async with (
        httpx.AsyncClient(timeout=30) as client,
        await AsyncConnection.connect(
            settings.admin_database_url, row_factory=dict_row, autocommit=True
        ) as conn,
    ):
        notion = Notion(client, await install_token(client), await member_tokens(client))
        # One community, one tenant: Notion pages sit next to the Drive files.
        saved, removed = await full_crawl(conn, notion, Embedder(), DRIVE_TENANT)
    log.info("saved %d pages, marked %d as deleted", saved, removed)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    asyncio.run(crawl())
