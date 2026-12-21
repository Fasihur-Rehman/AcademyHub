"""Create users and list the teachers of one academy."""

import sqlite3

import bcrypt

from app.database import get_connection
from app.errors import ValidationError
from app.validators import (
    check_email,
    check_level,
    check_mobile,
    check_name,
    check_password,
    check_role,
)


def create_user(name, email, mobile, password, role, level=None):
    """Insert a user and return the new id. Email and password may be None."""
    clean = _checked_fields(name, email, mobile, password, role, level)
    return _insert_user(clean)


def list_teachers(academy_id):
    """Return active teachers as dicts with id and name."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT users.id, users.name
            FROM academy_staff
            JOIN users ON users.id = academy_staff.user_id
            WHERE academy_staff.academy_id = ?
              AND users.role = 'teacher'
              AND users.status = 'active'
            ORDER BY users.name
            """,
            (academy_id,),
        ).fetchall()
    finally:
        connection.close()
    return [{"id": row["id"], "name": row["name"]} for row in rows]


def _checked_fields(name, email, mobile, password, role, level):
    """Validate each part of a new account."""
    ok, message = check_name(name)
    _raise_if_bad(ok, message)
    ok, message = check_role(role)
    _raise_if_bad(ok, message)
    ok, message = check_level(level)
    _raise_if_bad(ok, message)
    stored_level = None if level in (None, "") else level
    return {
        "name": str(name).strip(),
        "email": _optional_email(email),
        "mobile": _optional_mobile(mobile),
        "password_hash": _optional_password(password),
        "role": role,
        "level": stored_level,
    }


def _optional_email(email):
    """Return a lowercase email, or None when the caller omitted it."""
    if email is None:
        return None
    ok, message = check_email(email)
    _raise_if_bad(ok, message)
    return str(email).strip().lower()


def _optional_mobile(mobile):
    """Return a mobile stored as 03XXXXXXXXX, or None when omitted."""
    if mobile is None:
        return None
    ok, message = check_mobile(mobile)
    _raise_if_bad(ok, message)
    return message


def _optional_password(password):
    """Return a bcrypt hash, or None when the caller omitted the password."""
    if password is None:
        return None
    ok, message = check_password(password)
    _raise_if_bad(ok, message)
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def _insert_user(clean):
    """Save the user. A repeated email tells the person to log in."""
    connection = get_connection()
    try:
        cursor = connection.execute(
            """
            INSERT INTO users (name, email, mobile, password_hash, role, level)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                clean["name"],
                clean["email"],
                clean["mobile"],
                clean["password_hash"],
                clean["role"],
                clean["level"],
            ),
        )
        connection.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError as error:
        connection.rollback()
        if "users.email" not in str(error):
            raise
        raise ValidationError(
            "This email is already registered. Log in instead of creating a new account."
        ) from error
    finally:
        connection.close()


def _raise_if_bad(ok, message):
    """Turn a failed validator result into ValidationError."""
    if not ok:
        raise ValidationError(message)
