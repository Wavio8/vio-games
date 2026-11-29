import asyncio
import logging
from pathlib import Path

from psycopg import Error
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)
DB_ERRORS = (Error, OSError)


def connect(database_url: str) -> ConnectionPool:
    return ConnectionPool(
        database_url,
        kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 8},
        min_size=1, max_size=5, timeout=5, open=False,
    )


def initialize(pool: ConnectionPool) -> None:
    pool.open(wait=True)
    with pool.connection() as conn:
        conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"), prepare=False)


def purge_expired(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        lock = conn.execute("SELECT pg_try_advisory_xact_lock(403987027126887942) AS acquired").fetchone()
        if lock["acquired"]:
            conn.execute("DELETE FROM arcade_email_codes WHERE requested_at < now() - interval '2 days'")
            conn.execute("DELETE FROM arcade_rate_limits WHERE window_start < now() - interval '2 days'")
            conn.execute("DELETE FROM arcade_sessions WHERE refresh_expires_at <= now()")


async def maintain(pool: ConnectionPool) -> None:
    while True:
        try:
            await run_in_threadpool(purge_expired, pool)
        except DB_ERRORS as error:
            logger.warning("Database cleanup postponed (%s)", type(error).__name__)
        await asyncio.sleep(3600)
