import asyncio
import logging

import httpx

from tessera.config import get_settings
from tessera.connectors.google_drive import GoogleDrive

log = logging.getLogger("tessera.drive_preview")


async def preview() -> None:
    settings = get_settings()
    if not (
        settings.google_client_id
        and settings.google_client_secret
        and settings.google_refresh_token
    ):
        raise SystemExit("Google settings are missing in backend/.env, run `make google-login`")
    async with httpx.AsyncClient(timeout=30) as client:
        drive = GoogleDrive(
            client,
            settings.google_client_id,
            settings.google_client_secret.get_secret_value(),
            settings.google_refresh_token.get_secret_value(),
        )
        count = 0
        async for doc in drive.crawl():
            count += 1
            acl = ", ".join(f"{p.kind}:{p.value}" if p.value else p.kind for p in doc.acl)
            log.info(
                "%s\n  acl: %s\n  parents: %s\n  text: %d chars, %r\n",
                doc.title,
                acl or "(none)",
                ", ".join(doc.parent_ids),
                len(doc.text),
                doc.text[:60],
            )
    log.info("%d docs", count)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(preview())
