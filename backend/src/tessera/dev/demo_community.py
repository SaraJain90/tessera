"""Loads the Kubernetes community docs into the demo tenant (docs/decisions/0010)."""

import asyncio
import io
import logging
import re
import tarfile
from collections.abc import AsyncIterator
from uuid import UUID

import httpx
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import get_settings
from tessera.connectors.base import SourceDocument, SourcePrincipal
from tessera.retrieval.embedder import Embedder
from tessera.worker.index import full_crawl

log = logging.getLogger("tessera.demo_community")

REPO = "kubernetes/community"
# Pinned so the golden set keeps matching the corpus it was written against.
COMMIT = "0d3d74312c7457a6ee2cfefca9a048e9d2731391"
DEMO_TENANT = UUID("00000000-0000-0000-0000-000000000004")
SKIPPED_DIRS = ("elections/",)

MEMBERS = "members"
STEERING = "steering-committee"
CONDUCT = "coc-committee"
RESTRICTED = {"committee-steering/": STEERING, "committee-code-of-conduct/": CONDUCT}

DEMO_USERS = {
    "newcomer@demo.example": (MEMBERS,),
    "steering@demo.example": (MEMBERS, STEERING),
    "conduct@demo.example": (MEMBERS, CONDUCT),
    # The golden-set eval runs as this user, so it measures search and not permissions.
    "eval@demo.example": (MEMBERS, STEERING, CONDUCT),
}


def group_for(path: str) -> str:
    for prefix, group in RESTRICTED.items():
        if path.startswith(prefix):
            return group
    return MEMBERS


def title_of(path: str, text: str) -> str:
    heading = re.search(r"^#\s+(.+?)\s*#*\s*$", text, re.MULTILINE)
    return heading.group(1).strip() if heading else path


class KubernetesCommunity:
    source = "github"

    def __init__(self, files: dict[str, str]) -> None:
        self._files = files

    async def crawl(self) -> AsyncIterator[SourceDocument]:
        for path, text in sorted(self._files.items()):
            yield SourceDocument(
                source="github",
                external_id=path,
                title=title_of(path, text),
                url=f"https://github.com/{REPO}/blob/{COMMIT}/{path}",
                text=text,
                updated_at=None,
                acl=(SourcePrincipal("group", group_for(path)),),
            )


async def download(http: httpx.AsyncClient) -> dict[str, str]:
    """Every Markdown file at COMMIT, keyed by its path in the repo."""
    response = await http.get(f"https://codeload.github.com/{REPO}/tar.gz/{COMMIT}")
    response.raise_for_status()
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
        for member in archive.getmembers():
            # Paths start with "community-<commit>/".
            path = member.name.split("/", 1)[-1]
            if not member.isfile() or not path.endswith(".md") or path.startswith(SKIPPED_DIRS):
                continue
            data = archive.extractfile(member)
            if data:
                files[path] = data.read().decode("utf-8", errors="replace")
    return files


async def create_demo_tenant(conn: AsyncConnection, tenant_id: UUID) -> None:
    async with conn.transaction():
        await conn.execute(
            "INSERT INTO tenants (id, name) VALUES (%s, 'Kubernetes community (demo)') "
            "ON CONFLICT (id) DO NOTHING",
            (tenant_id,),
        )
        groups: dict[str, UUID] = {}
        for name in (MEMBERS, STEERING, CONDUCT):
            cur = await conn.execute(
                "INSERT INTO groups (tenant_id, source, external_id, name) "
                "VALUES (%s, 'github', %s, %s) "
                "ON CONFLICT (tenant_id, source, external_id) DO UPDATE SET name = EXCLUDED.name "
                "RETURNING id",
                (tenant_id, name, name),
            )
            groups[name] = (await cur.fetchone())["id"]
        for email, memberships in DEMO_USERS.items():
            cur = await conn.execute(
                "INSERT INTO users (tenant_id, email) VALUES (%s, %s) "
                "ON CONFLICT (tenant_id, email) DO UPDATE SET email = EXCLUDED.email "
                "RETURNING id",
                (tenant_id, email),
            )
            user_id = (await cur.fetchone())["id"]
            for name in memberships:
                await conn.execute(
                    "INSERT INTO group_members (group_id, user_id) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (groups[name], user_id),
                )


async def _main() -> None:
    url = get_settings().admin_database_url
    if not url:
        raise SystemExit("TESSERA_ADMIN_DATABASE_URL is not set")
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as http:
        files = await download(http)
    log.info("%d Markdown files, %d KB", len(files), sum(map(len, files.values())) // 1024)
    async with await AsyncConnection.connect(url, row_factory=dict_row, autocommit=True) as conn:
        await create_demo_tenant(conn, DEMO_TENANT)
        saved, removed = await full_crawl(conn, KubernetesCommunity(files), Embedder(), DEMO_TENANT)
    log.info("saved %d docs, marked %d as deleted", saved, removed)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(_main())
