"""Create users, sign them in, and manage academy staff."""

import datetime
import secrets
import sqlite3

import bcrypt

from app.database import get_connection
from app.errors import NotFoundError, ValidationError
from app.services.teacher import get_teacher_batches
from app.validators import (
    check_email,
    check_level,
    check_mobile,
    check_name,
    check_password,
    check_required,
    check_role,
    check_staff_role,
)

WRONG_LOGIN = "The email or password is not correct. Check both and try again."
LOCK_MINUTES = 15
MAX_FAILURES = 5


def create_user(name, email, mobile, password, role, level=None):
    """Insert a user and return the new id. Email and password may be None."""
    connection = get_connection()
    try:
        user_id = save_new_user(connection, name, email, mobile, password, role, level)
        connection.commit()
        return user_id
    except (ValidationError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()


def save_new_user(connection, name, email, mobile, password, role, level=None):
    """Insert a user inside the caller's transaction and return the id."""
    clean = _checked_fields(name, email, mobile, password, role, level)
    return _insert_row(connection, clean)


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


def _insert_row(connection, clean):
    """Save the user. A repeated email tells the person to log in."""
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
    except sqlite3.IntegrityError as error:
        if "users.email" not in str(error):
            raise
        raise ValidationError(
            "This email is already registered. Log in instead of creating a new account."
        ) from error
    return cursor.lastrowid


def _raise_if_bad(ok, message):
    """Turn a failed validator result into ValidationError."""
    if not ok:
        raise ValidationError(message)


def login_user(email, password):
    """Return the signed-in user, or raise ValidationError."""
    ok, message = check_email(email)
    _raise_if_bad(ok, message)
    row = _user_by_email(str(email).strip().lower())
    if row is None:
        raise ValidationError(WRONG_LOGIN)
    _refuse_unavailable(row)
    if not _password_matches(row["password_hash"], password):
        _record_failure(row)
        raise ValidationError(WRONG_LOGIN)
    _clear_failures(row["id"])
    return _login_view(row)


def change_password(user_id, current_password, new_password):
    """Store a new hash and return the new session version."""
    row = _user_by_id(user_id)
    _check_current_password(row, current_password)
    ok, message = check_password(new_password)
    _raise_if_bad(ok, message)
    return _save_password(user_id, new_password)


def end_session(user_id):
    """Increase the session version so the old cookie stops working."""
    connection = get_connection()
    try:
        connection.execute(
            "UPDATE users SET session_version = session_version + 1 WHERE id = ?",
            (user_id,),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def admin_academy(user_id):
    """Return the academy owned by this admin, or None."""
    row = _fetch_one(
        "SELECT id, name, status, reject_reason FROM academies WHERE admin_id = ?",
        (user_id,),
    )
    if row is None:
        return None
    return dict(row)


def _user_by_email(email):
    """Load one user by the stored email."""
    return _fetch_one("SELECT * FROM users WHERE email = ?", (email,))


def _user_by_id(user_id):
    """Load one user by id."""
    return _fetch_one("SELECT * FROM users WHERE id = ?", (user_id,))


def _fetch_one(query, values):
    """Run one query and close the connection."""
    connection = get_connection()
    try:
        return connection.execute(query, values).fetchone()
    finally:
        connection.close()


def _refuse_unavailable(row):
    """Stop a locked or inactive account before checking the password."""
    if row["status"] != "active":
        raise ValidationError(
            "This account is not active. Ask an administrator if you need it restored."
        )
    if _still_locked(row["locked_until"]):
        raise ValidationError(
            f"This account is locked until {row['locked_until']}. Wait, then try again."
        )


def _still_locked(locked_until):
    """Return True when the lock time is still in the future."""
    if not locked_until:
        return False
    try:
        until = datetime.datetime.strptime(locked_until, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    return datetime.datetime.now() < until


def _password_matches(stored, password):
    """Return True when the bcrypt hash matches the typed password."""
    if not stored or password is None:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), stored.encode("utf-8"))
    except ValueError:
        return False


def _record_failure(row):
    """Count a wrong password, and lock the account on the fifth failure."""
    failures = row["failed_logins"] + 1
    locked_until = None
    if failures >= MAX_FAILURES:
        failures = 0
        locked_until = _later(LOCK_MINUTES)
    _save_failures(row["id"], failures, locked_until)


def _save_failures(user_id, failures, locked_until):
    """Store the failure count and any new lock time."""
    connection = get_connection()
    try:
        connection.execute(
            "UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?",
            (failures, locked_until, user_id),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _clear_failures(user_id):
    """Forget old failures after a successful login."""
    connection = get_connection()
    try:
        connection.execute(
            "UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?",
            (user_id,),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _later(minutes):
    """Return a local timestamp that many minutes from now."""
    moment = datetime.datetime.now() + datetime.timedelta(minutes=minutes)
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _login_view(row):
    """Return the fields the login page stores in the session."""
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "must_change_password": row["must_change_password"],
        "session_version": row["session_version"],
    }


def _check_current_password(row, current_password):
    """Refuse a password change when the current password is wrong."""
    if row is None or not _password_matches(row["password_hash"], current_password):
        raise ValidationError(
            "The current password is not correct. Enter the password you use to log in."
        )


def list_staff(academy_id):
    """Return the teachers and front desk users of one academy."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT users.id, users.name, users.email, users.mobile, users.role, users.status,
                   academy_staff.qualification, academy_staff.subjects, academy_staff.experience
            FROM academy_staff
            JOIN users ON users.id = academy_staff.user_id
            WHERE academy_staff.academy_id = ?
            ORDER BY users.name
            """,
            (academy_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def create_staff(
    academy_id,
    name,
    email,
    mobile,
    role,
    qualification="",
    subjects="",
    experience="",
    confirm_link=False,
):
    """Add a teacher or front desk user, or ask before linking an existing teacher."""
    clean = _clean_staff(name, email, mobile, role, qualification, subjects, experience)
    existing = _user_by_email(clean["email"])
    if existing is not None:
        return _link_existing(academy_id, existing, clean, confirm_link)
    return _add_new_staff(academy_id, clean)


def update_staff(academy_id, user_id, name, mobile, qualification, subjects, experience):
    """Change the name, mobile, and teacher details of one staff member."""
    member = _staff_member(academy_id, user_id)
    clean = _clean_profile(member["role"], name, mobile, qualification, subjects, experience)
    _save_profile(academy_id, user_id, clean)


def deactivate_staff(academy_id, user_id):
    """Deactivate a staff account that is not teaching an open class here."""
    member = _staff_member(academy_id, user_id)
    if member["status"] == "deactivated":
        raise ValidationError("This account is already deactivated.")
    if member["role"] == "teacher" and _teaching_here(academy_id, user_id):
        raise ValidationError(
            "This teacher still has classes at your academy. Reassign those batches before deactivating the account."
        )
    _set_status(user_id, "deactivated")


def _clean_staff(name, email, mobile, role, qualification, subjects, experience):
    """Validate a new staff account."""
    clean = _clean_profile(role, name, mobile, qualification, subjects, experience)
    ok, message = check_staff_role(role)
    _raise_if_bad(ok, message)
    ok, message = check_email(email)
    _raise_if_bad(ok, message)
    clean["email"] = str(email).strip().lower()
    clean["role"] = role
    return clean


def _clean_profile(role, name, mobile, qualification, subjects, experience):
    """Validate the fields that can be edited later."""
    ok, message = check_name(name)
    _raise_if_bad(ok, message)
    ok, mobile_value = check_mobile(mobile)
    _raise_if_bad(ok, mobile_value)
    return {
        "name": str(name).strip(),
        "mobile": mobile_value,
        "qualification": _staff_detail(role, qualification, "qualification", 100),
        "subjects": _staff_detail(role, subjects, "subjects", 150),
        "experience": _staff_detail(role, experience, "experience", 100),
    }


def _staff_detail(role, value, label, limit):
    """Require teacher details, and store a blank for front desk."""
    if role != "teacher":
        return ""
    ok, message = check_required(value, label, limit)
    _raise_if_bad(ok, message)
    return message


def _link_existing(academy_id, existing, clean, confirm_link):
    """Link a teacher who already has an account, after the admin confirms."""
    _refuse_wrong_link(existing, clean["role"])
    if _already_linked(academy_id, existing["id"]):
        raise ValidationError("This teacher is already on your staff list.")
    if not confirm_link:
        return {"needs_confirmation": True, "user_id": existing["id"], "name": existing["name"]}
    _save_link(academy_id, existing["id"], clean)
    return _staff_result(existing["id"], existing["name"], None, True)


def _refuse_wrong_link(existing, role):
    """Only an active teacher can be linked to another academy."""
    if existing["role"] != "teacher" or role != "teacher":
        raise ValidationError("This email belongs to another account. Use a different email.")
    if existing["status"] != "active":
        raise ValidationError("This teacher account is not active. Restore it before linking.")


def _add_new_staff(academy_id, clean):
    """Create the account, force a password change, and link it to the academy."""
    temporary = secrets.token_hex(4) + "a1"
    connection = get_connection()
    try:
        user_id = save_new_user(
            connection, clean["name"], clean["email"], clean["mobile"], temporary, clean["role"]
        )
        connection.execute(
            "UPDATE users SET must_change_password = 1 WHERE id = ?",
            (user_id,),
        )
        _insert_staff(connection, academy_id, user_id, clean)
        connection.commit()
    except (ValidationError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()
    return _staff_result(user_id, clean["name"], temporary, False)


def _save_link(academy_id, user_id, clean):
    """Attach an existing teacher to this academy."""
    connection = get_connection()
    try:
        _insert_staff(connection, academy_id, user_id, clean)
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _insert_staff(connection, academy_id, user_id, clean):
    """Insert one academy_staff row."""
    connection.execute(
        """
        INSERT INTO academy_staff (academy_id, user_id, qualification, subjects, experience)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            academy_id,
            user_id,
            clean["qualification"],
            clean["subjects"],
            clean["experience"],
        ),
    )


def _staff_result(user_id, name, temporary, linked):
    """Return the same keys for a new account and a linked account."""
    return {
        "needs_confirmation": False,
        "user_id": user_id,
        "name": name,
        "temporary_password": temporary,
        "linked": linked,
    }


def _already_linked(academy_id, user_id):
    """Return True when this person is already on the academy staff list."""
    row = _fetch_one(
        "SELECT user_id FROM academy_staff WHERE academy_id = ? AND user_id = ?",
        (academy_id, user_id),
    )
    return row is not None


def _staff_member(academy_id, user_id):
    """Load one teacher or front desk user that belongs to this academy."""
    row = _fetch_one(
        """
        SELECT users.id, users.role, users.status
        FROM academy_staff
        JOIN users ON users.id = academy_staff.user_id
        WHERE academy_staff.academy_id = ? AND academy_staff.user_id = ?
        """,
        (academy_id, user_id),
    )
    if row is None:
        raise NotFoundError(
            "That staff member is not on your academy. Choose someone from your staff list."
        )
    if row["role"] not in ("teacher", "front_desk"):
        raise ValidationError("Only a teacher or a front desk account can be changed here.")
    return row


def _save_profile(academy_id, user_id, clean):
    """Store a staff profile change."""
    connection = get_connection()
    try:
        connection.execute(
            "UPDATE users SET name = ?, mobile = ? WHERE id = ?",
            (clean["name"], clean["mobile"], user_id),
        )
        connection.execute(
            """
            UPDATE academy_staff
            SET qualification = ?, subjects = ?, experience = ?
            WHERE academy_id = ? AND user_id = ?
            """,
            (clean["qualification"], clean["subjects"], clean["experience"], academy_id, user_id),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _teaching_here(academy_id, user_id):
    """Return True when this teacher still has a class at this academy."""
    for batch in get_teacher_batches(user_id):
        if batch.get("academy_id") == academy_id:
            return True
    return False


def _set_status(user_id, status):
    """Change one user status."""
    connection = get_connection()
    try:
        connection.execute("UPDATE users SET status = ? WHERE id = ?", (status, user_id))
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _save_password(user_id, new_password):
    """Replace the hash, clear the forced change, and bump the session."""
    hashed = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    connection = get_connection()
    try:
        connection.execute(
            """
            UPDATE users
            SET password_hash = ?, must_change_password = 0,
                session_version = session_version + 1
            WHERE id = ?
            """,
            (hashed, user_id),
        )
        connection.commit()
        saved = connection.execute(
            "SELECT session_version FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()
    return saved["session_version"]
