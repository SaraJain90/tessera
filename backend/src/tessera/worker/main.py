import asyncio
import logging
import signal

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from tessera.config import get_settings
from tessera.worker.queue import ChangeEvent, drain

log = logging.getLogger("tessera.worker")

CHANNEL = "tessera_changes"
# Also picks up retries whose backoff ended, which send no notification.
IDLE_WAIT_SECONDS = 5.0


async def handle(conn: AsyncConnection, event: ChangeEvent) -> None:
    # TODO(week 5): apply the change. No source enqueues events until then.
    log.info("event id=%s kind=%s external_id=%s", event.id, event.kind, event.external_id)


async def run(stop: asyncio.Event, idle_wait: float = IDLE_WAIT_SECONDS) -> None:
    settings = get_settings()
    url = settings.admin_database_url
    if not url:
        raise ValueError("database URL is not set")
    async with await AsyncConnection.connect(url, row_factory=dict_row, autocommit=True) as work:
        async with await AsyncConnection.connect(url, autocommit=True) as listener:
            await listener.execute(f"LISTEN {CHANNEL}")
            log.info("worker started")
            while not stop.is_set():
                if await drain(work, handle, settings.max_event_attempts):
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
