"""SQLite connection, table setup, and the shared audit log."""

import os
import sqlite3

from app.errors import ValidationError
from app.utils import current_time, data_path, resource_path


def database_file():
    """Return the database path, honoring ACADEMYHUB_DB in tests."""
    override = os.environ.get("ACADEMYHUB_DB")
    if override:
        return override
    return data_path("academyhub.db")


def get_connection():
    """Open a connection with named rows and foreign keys turned on."""
    connection = sqlite3.connect(database_file())
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db():
    """Create any missing tables from schema.sql."""
    schema_file = resource_path(os.path.join("app", "schema.sql"))
    connection = get_connection()
    try:
        with open(schema_file, encoding="utf-8") as handle:
            connection.executescript(handle.read())
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def log_action(connection, user_id, action, item):
    """Write one audit row inside the caller's transaction."""
    if action is None or not str(action).strip():
        raise ValidationError("An audit action needs a short name, such as approve_academy.")
    if item is None or not str(item).strip():
        raise ValidationError("An audit item needs a description of what changed.")
    connection.execute(
        """
        INSERT INTO audit_log (user_id, action, item, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (user_id, str(action).strip(), str(item).strip(), current_time()),
    )
