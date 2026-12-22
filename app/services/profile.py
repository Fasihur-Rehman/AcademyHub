"""Academy profile editing, including the logo upload."""

import os
import secrets

from app.database import get_connection, log_action
from app.errors import NotFoundError, ValidationError
from app.utils import data_path
from app.validators import PROGRAMS, check_required

MAX_LOGO_BYTES = 2 * 1024 * 1024
LOGO_FOLDER = os.path.join("uploads", "logos")
SIGNATURES = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"))
TEXT_FIELDS = (("name", "academy name", 100), ("description", "description", 1000),
               ("address", "address", 200), ("contact", "contact", 50),
               ("working_hours", "working hours", 100))


def get_profile(academy_id):
    """Return the editable profile of one academy."""
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT id, name, description, address, contact, working_hours, programs, logo_path "
            "FROM academies WHERE id = ?",
            (academy_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NotFoundError("Academy not found. Ask a platform admin to check your account.")
    return dict(row)


def _clean_text(data):
    """Return clean text fields and the problems found."""
    clean, problems = {}, []
    for field, label, limit in TEXT_FIELDS:
        ok, value = check_required(data.get(field), label, limit)
        clean[field] = value
        if not ok:
            problems.append(value)
    return clean, problems


def _clean_programs(text):
    """Return the programs as 'A, B', or None when one is not allowed."""
    parts = [part.strip() for part in str(text or "").split(",") if part.strip()]
    if not parts or any(part not in PROGRAMS for part in parts):
        return None
    return ", ".join(parts)


def check_logo(content):
    """Return the file extension for a valid logo, or raise ValidationError."""
    if len(content) > MAX_LOGO_BYTES:
        raise ValidationError("The logo is larger than 2 MB. Choose a smaller JPG or PNG.")
    for signature, extension in SIGNATURES:
        if content.startswith(signature):
            return extension
    raise ValidationError("The logo must be a JPG or PNG picture.")


def save_logo(content):
    """Write the logo under a random name and return its relative path."""
    extension = check_logo(content)
    name = secrets.token_hex(16) + extension
    folder = data_path(LOGO_FOLDER)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "wb") as handle:
        handle.write(content)
    return os.path.join(LOGO_FOLDER, name).replace(os.sep, "/")


def update_academy_profile(academy_id, data, logo=None):
    """Save the profile fields and, if given, a new logo (bytes)."""
    clean, problems = _clean_text(data)
    programs = _clean_programs(data.get("programs"))
    if programs is None:
        problems.append("Choose programs from: " + ", ".join(PROGRAMS) + ", separated by commas.")
    if problems:
        raise ValidationError(" ".join(problems))
    logo_path = save_logo(logo) if logo else None
    connection = get_connection()
    try:
        _write_profile(connection, academy_id, clean, programs, logo_path)
        log_action(connection, data.get("user_id"), "update_profile", clean["name"])
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _write_profile(connection, academy_id, clean, programs, logo_path):
    """Run the profile update inside the open transaction."""
    connection.execute(
        "UPDATE academies SET name = ?, description = ?, address = ?, contact = ?, "
        "working_hours = ?, programs = ? WHERE id = ?",
        (clean["name"], clean["description"], clean["address"], clean["contact"],
         clean["working_hours"], programs, academy_id),
    )
    if logo_path:
        connection.execute("UPDATE academies SET logo_path = ? WHERE id = ?", (logo_path, academy_id))
