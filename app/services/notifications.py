"""Save notifications without stopping the action that asked for them."""

import logging
import sqlite3

from app.database import get_connection
from app.utils import current_time

logger = logging.getLogger(__name__)


def notify(user_id, message):
    """Save a pending notification.

    logging writes a server-side note when the save fails. The caller still finishes,
    because a missed notice must not undo an enrollment or a payment.
    """
    if user_id is None or message is None or not str(message).strip():
        logger.error("Notification skipped because the user or the message was empty.")
        return
    connection = None
    try:
        connection = get_connection()
        connection.execute(
            """
            INSERT INTO notifications (user_id, message, status, attempts, created_at)
            VALUES (?, ?, 'pending', 0, ?)
            """,
            (user_id, str(message).strip(), current_time()),
        )
        connection.commit()
    except sqlite3.Error:
        if connection is not None:
            connection.rollback()
        logger.exception("The notification could not be saved. The main action still stands.")
    finally:
        if connection is not None:
            connection.close()
