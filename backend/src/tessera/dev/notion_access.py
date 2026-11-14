import asyncio
import logging
import statistics

import httpx

from tessera.connectors.notion import Access, Notion, check_pages, page_title
from tessera.dev.notion_tokens import install_token, member_tokens

log = logging.getLogger("tessera.notion_access")


def p50_p95(seconds: list[float]) -> tuple[float, float]:
    cuts = statistics.quantiles(seconds, n=20, method="inclusive")
    return cuts[9], cuts[18]


async def report() -> None:
    async with httpx.AsyncClient(timeout=20) as client:
        notion = Notion(client, await install_token(client), {})
        pages = {page_id: page_title(p) for page_id, p in (await notion.pages()).items()}
        members = await member_tokens(client)
    page_ids = sorted(pages, key=lambda p: pages[p])
    table: dict[str, dict[str, Access]] = {}
    seconds: list[float] = []
    for email, token in sorted(members.items()):
        table[email], member_seconds = await check_pages(token, page_ids)
        seconds += member_seconds

    emails = sorted(table)
    log.info("%-30s %s", "page", "  ".join(e.split("@")[0][:14].ljust(14) for e in emails))
    for page_id in page_ids:
        row = "  ".join(table[e][page_id].value.ljust(14) for e in emails)
        log.info("%-30s %s", pages[page_id][:30], row)
    if len(seconds) >= 2:
        p50, p95 = p50_p95(seconds)
        log.info("\n%d fetches, p50 %.0f ms, p95 %.0f ms", len(seconds), p50 * 1000, p95 * 1000)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    asyncio.run(report())
