"""Background work that runs while the site is open."""

import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager

from app.database import get_connection
from app.services.enrollment import expire_old_holds
from app.services.gateway import settle_unconfirmed_payments
from app.services.notifications import send_pending_notifications

logger = logging.getLogger(__name__)
JOB_SECONDS = 5 * 60


@asynccontextmanager
async def start_jobs(app):
    """Run the shared jobs until the site is shutting down."""
    stop = asyncio.Event()
    task = asyncio.create_task(_loop(stop))
    try:
        yield
    finally:
        stop.set()
        await task


async def _loop(stop):
    """Wait five minutes between each run."""
    while not stop.is_set():
        await run_jobs()
        try:
            await asyncio.wait_for(stop.wait(), timeout=JOB_SECONDS)
        except asyncio.TimeoutError:
            pass


async def run_jobs():
    """Expire old holds, settle payments, and send notices."""
    await asyncio.to_thread(_expire_holds)
    await settle_unconfirmed_payments()
    await asyncio.to_thread(send_pending_notifications)


def _expire_holds():
    """Call Khizer's hold expiry and commit the result."""
    connection = get_connection()
    try:
        expire_old_holds(connection)
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        logger.exception("Old enrollment holds could not be cancelled.")
    finally:
        connection.close()
