import asyncio
import logging
import signal
from datetime import timedelta
from uuid import UUID

import httpx
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import Settings, get_settings
from tessera.retrieval.embedder import Embedder
from tessera.worker import sync
from tessera.worker.queue import ChangeEvent, drain

log = logging.getLogger("tessera.worker")

CHANNEL = "tessera_changes"
# Also picks up retries whose backoff ended, which send no notification.
IDLE_WAIT_SECONDS = 5.0


async def handle(conn: AsyncConnection, event: ChangeEvent) -> None:
    # TODO(week 5): apply the change. No source enqueues events until then.
    log.info("event id=%s kind=%s external_id=%s", event.id, event.kind, event.external_id)


class Syncer:
    """Runs one sync job at a time between queue events. The model loads on the first sync."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.client = client
        self.tenant = UUID(settings.sync_tenant_id) if settings.sync_tenant_id else None
        self.sources = sync.configured_sources(settings)
        self.interval = timedelta(minutes=settings.sync_interval_minutes)
        self._embedder: Embedder | None = None

    async def run_one(self, conn: AsyncConnection) -> bool:
        job = await sync.next_job(conn, self.tenant, self.sources, self.interval)
        if job is None:
            return False
        if self._embedder is None:
            self._embedder = Embedder()
        await sync.run_job(conn, job, self.settings, self.client, self._embedder)
        return True


async def run(stop: asyncio.Event, idle_wait: float = IDLE_WAIT_SECONDS) -> None:
    settings = get_settings()
    url = settings.admin_database_url
    if not url:
        raise ValueError("database URL is not set")
    async with (
        httpx.AsyncClient(timeout=30) as client,
        await AsyncConnection.connect(url, row_factory=dict_row, autocommit=True) as work,
        await AsyncConnection.connect(url, autocommit=True) as listener,
    ):
        syncer = Syncer(settings, client)
        await listener.execute(f"LISTEN {CHANNEL}")
        log.info(
            "worker started, syncing %s and every community that connected Drive, every %s minutes",
            ", ".join(syncer.sources) or "nothing of its own",
            settings.sync_interval_minutes,
        )
        while not stop.is_set():
            # Change events (permission changes first) always go before a slow full sync.
            if await drain(work, handle, settings.max_event_attempts):
                continue
            if await syncer.run_one(work):
                continue
            async for _ in listener.notifies(timeout=idle_wait, stop_after=1):
                pass
    log.info("worker stopped")


async def _main() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await run(stop)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(_main())


if __name__ == "__main__":
    main()
