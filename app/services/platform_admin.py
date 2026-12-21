"""Academy registration and the platform admin's decision."""

import os
import secrets
import sqlite3

from app.database import get_connection, log_action
from app.errors import NotFoundError, ValidationError
from app.services.accounts import save_new_user
from app.services.notifications import notify
from app.utils import data_path
from app.validators import check_document, check_email, check_programs, check_required


def submit_academy(applicant, academy, document):
    """Save a pending academy and its admin together, or save neither."""
    clean = _clean_academy(academy)
    stored_name = _checked_file(document)
    connection = get_connection()
    try:
        admin_id = _insert_admin(connection, applicant)
        academy_id = _insert_academy(connection, admin_id, clean, stored_name)
        connection.commit()
        return academy_id
    except (ValidationError, sqlite3.Error):
        connection.rollback()
        _remove_document(stored_name)
        raise
    finally:
        connection.close()


def list_pending_academies():
    """Return academies that are still waiting for a decision."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT academies.id, academies.name, academies.area, academies.city,
                   users.name AS admin_name
            FROM academies
            JOIN users ON users.id = academies.admin_id
            WHERE academies.status = 'pending'
            ORDER BY academies.id
            """
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def get_registration(academy_id):
    """Return one academy with its admin, or None."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT academies.*, users.name AS admin_name, users.email AS admin_email,
                   users.mobile AS admin_mobile
            FROM academies
            JOIN users ON users.id = academies.admin_id
            WHERE academies.id = ?
            """,
            (academy_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    return dict(row)


def document_file(stored_name):
    """Return the upload path for a plain stored file name."""
    if not stored_name or stored_name != os.path.basename(stored_name):
        raise NotFoundError("This registration has no document. Ask the academy to apply again.")
    path = os.path.join(data_path("uploads"), stored_name)
    if not os.path.isfile(path):
        raise NotFoundError("The document file is missing. Ask the academy to apply again.")
    return path


def approve_academy(academy_id, admin_id):
    """Mark a pending academy as approved and tell its owner."""
    connection = get_connection()
    try:
        row = _pending(connection, academy_id)
        connection.execute(
            "UPDATE academies SET status = 'approved', reject_reason = NULL WHERE id = ?",
            (academy_id,),
        )
        log_action(connection, admin_id, "approve_academy", f"academy {academy_id}")
        connection.commit()
    except (ValidationError, NotFoundError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()
    notify(row["admin_id"], f"{row['name']} is approved. You can now manage the academy.")


def reject_academy(academy_id, admin_id, reason):
    """Reject a pending academy and tell its owner the reason."""
    clean_reason = _reason(reason)
    connection = get_connection()
    try:
        row = _pending(connection, academy_id)
        connection.execute(
            """
            UPDATE academies
            SET status = 'rejected', reject_reason = ?
            WHERE id = ?
            """,
            (clean_reason, academy_id),
        )
        log_action(connection, admin_id, "reject_academy", f"academy {academy_id}")
        connection.commit()
    except (ValidationError, NotFoundError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()
    notify(row["admin_id"], f"{row['name']} was not approved. Reason: {clean_reason}")


def _insert_admin(connection, applicant):
    """Create the academy admin on the open transaction."""
    applicant = applicant or {}
    return save_new_user(
        connection,
        applicant.get("name"),
        applicant.get("email"),
        applicant.get("mobile"),
        applicant.get("password"),
        "academy_admin",
    )


def _clean_academy(academy):
    """Validate every academy field, including the area."""
    academy = academy or {}
    return {
        "name": _text(academy, "name", "academy name", 100),
        "area": _text(academy, "area", "area", 80),
        "city": _text(academy, "city", "city", 80),
        "address": _text(academy, "address", "address", 200),
        "contact": _text(academy, "contact", "contact number", 40),
        "email": _academy_email(academy.get("email")),
        "programs": _programs(academy.get("programs")),
        "description": _text(academy, "description", "description", 1000),
        "working_hours": _text(academy, "working_hours", "working hours", 100),
    }


def _text(data, key, label, limit):
    """Return cleaned required text, or raise ValidationError."""
    ok, message = check_required(data.get(key), label, limit)
    if not ok:
        raise ValidationError(message)
    return message


def _academy_email(email):
    """Return a lowercase academy email."""
    ok, message = check_email(email)
    if not ok:
        raise ValidationError(message)
    return str(email).strip().lower()


def _programs(programs):
    """Return the programs as one stored string."""
    ok, message = check_programs(programs)
    if not ok:
        raise ValidationError(message)
    return message


def _reason(reason):
    """Return a rejection reason, which is required."""
    ok, message = check_required(reason, "reason", 500)
    if not ok:
        raise ValidationError(message)
    return message


def _checked_file(document):
    """Validate the upload and return the stored file name."""
    filename, content = _document_parts(document)
    ok, extension = check_document(filename, content)
    if not ok:
        raise ValidationError(extension)
    return _write_document(content, extension)


def _document_parts(document):
    """Read the file name and bytes from the upload dict."""
    if not document:
        return None, None
    return document.get("filename"), document.get("content")


def _write_document(content, extension):
    """Save the document under a random name."""
    folder = data_path("uploads")
    os.makedirs(folder, exist_ok=True)
    name = secrets.token_hex(16) + extension
    with open(os.path.join(folder, name), "wb") as handle:
        handle.write(content)
    return name


def _remove_document(name):
    """Delete an upload when the academy could not be saved."""
    path = os.path.join(data_path("uploads"), name)
    if os.path.isfile(path):
        os.remove(path)


def _insert_academy(connection, admin_id, clean, document_path):
    """Insert the pending academy and return its id."""
    cursor = connection.execute(
        """
        INSERT INTO academies (
            admin_id, name, area, city, address, contact, email, programs,
            description, working_hours, document_path, status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
        """,
        (
            admin_id,
            clean["name"],
            clean["area"],
            clean["city"],
            clean["address"],
            clean["contact"],
            clean["email"],
            clean["programs"],
            clean["description"],
            clean["working_hours"],
            document_path,
        ),
    )
    return cursor.lastrowid


def _pending(connection, academy_id):
    """Load an academy that is still waiting for a decision."""
    row = connection.execute(
        "SELECT * FROM academies WHERE id = ?",
        (academy_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError(
            "That registration was not found. Go back to the list and choose another academy."
        )
    if row["status"] != "pending":
        raise ValidationError(
            "This academy is not waiting for a decision. Refresh the list and choose a pending one."
        )
    return row
