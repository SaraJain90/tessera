from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


def make_pool(conninfo: str | None) -> AsyncConnectionPool:
    """Create a closed pool. Call `await pool.open()` before use."""
    # An empty conninfo makes libpq fall back to local defaults and connect as the OS user.
    if not conninfo:
        raise ValueError("database URL is not set")
    return AsyncConnectionPool(
        conninfo=conninfo,
        min_size=1,
        max_size=10,
        kwargs={"row_factory": dict_row},
        open=False,
    )
