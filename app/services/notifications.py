"""Save notifications without stopping the action that asked for them."""

import logging
import sqlite3
from datetime import datetime, timedelta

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


def list_user_notifications(user_id):
    """Return this person's notices, newest first."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT message, status, created_at
            FROM notifications
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def send_pending_notifications():
    """Mark due pending notices as sent, or failed after three tries."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT id, attempts, created_at
            FROM notifications
            WHERE status = 'pending' AND attempts < 3
            """
        ).fetchall()
        for row in rows:
            if _due(row):
                _attempt(connection, row)
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        logger.exception("Pending notifications could not be sent.")
    finally:
        connection.close()


def _due(row):
    """Wait five minutes between each try."""
    try:
        created = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return False
    wait = timedelta(minutes=5 * row["attempts"])
    return datetime.now() >= created + wait


def _attempt(connection, row):
    """Simulate a send. Three failures mark the notice as failed."""
    try:
        _simulate_send()
        connection.execute(
            "UPDATE notifications SET status = 'sent', attempts = attempts + 1 WHERE id = ?",
            (row["id"],),
        )
    except RuntimeError:
        attempts = row["attempts"] + 1
        status = "failed" if attempts >= 3 else "pending"
        connection.execute(
            "UPDATE notifications SET status = ?, attempts = ? WHERE id = ?",
            (status, attempts, row["id"]),
        )


def _simulate_send():
    """Stand in for SMS. Tests can replace this to force a failure."""
    return True
