import asyncio
import logging
import sys

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.acl.principals import load_identity, set_scope
from tessera.config import get_settings
from tessera.dev.drive_users import DRIVE_TENANT
from tessera.retrieval.embedder import Embedder
from tessera.retrieval.keyword import Hit, keyword_search
from tessera.retrieval.vector import vector_search

log = logging.getLogger("tessera.compare_users")


def _titles(hits: list[Hit]) -> str:
    return ", ".join(f"{h.title} ({h.score:.2f})" for h in hits) or "nothing"


async def compare(query: str) -> None:
    url = get_settings().database_url
    if not url:
        raise SystemExit("TESSERA_DATABASE_URL is not set")
    [embedding] = await Embedder().embed([query])
    # The API's role, so Row Level Security applies exactly as it does for a real request.
    async with await AsyncConnection.connect(url, row_factory=dict_row) as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "SELECT email FROM users WHERE tenant_id = %s ORDER BY email", (DRIVE_TENANT,)
            )
            emails = [r["email"] for r in await cur.fetchall()]
        for email in emails:
            async with conn.transaction():
                identity = await load_identity(conn, DRIVE_TENANT, email)
                assert identity is not None
                principals = await set_scope(conn, identity)
                keyword = await keyword_search(
                    conn, tenant_id=DRIVE_TENANT, principals=principals, query=query, limit=3
                )
                vector = await vector_search(
                    conn,
                    tenant_id=DRIVE_TENANT,
                    principals=principals,
                    embedding=embedding,
                    limit=3,
                )
            log.info("%s\n  keyword: %s\n  vector:  %s", email, _titles(keyword), _titles(vector))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if len(sys.argv) != 2 or not sys.argv[1].strip():
        raise SystemExit('usage: make compare Q="who is the title sponsor"')
    asyncio.run(compare(sys.argv[1]))
