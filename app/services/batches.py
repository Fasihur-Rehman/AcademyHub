"""Academy batch management and teacher schedule checks."""

import datetime
import sqlite3

from app.database import get_connection
from app.errors import NotFoundError, ValidationError
from app.utils import times_overlap

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def list_academy_batches(academy_id):
    """Return all batches owned by an academy for its management page."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT batches.*, courses.name AS course_name, users.name AS teacher_name
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            JOIN users ON users.id = batches.teacher_id
            WHERE courses.academy_id = ?
            ORDER BY batches.start_date, batches.start_time, batches.id
            """,
            (academy_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def create_batch(
    academy_id, course_id, teacher_id, name, days, start_time, end_time,
    start_date, end_date, capacity,
):
    """Validate a schedule and save it under an immediate write lock."""
    clean = _clean_batch(name, days, start_time, end_time, start_date, end_date, capacity)
    course_id = _positive_integer(course_id, "course")
    teacher_id = _positive_integer(teacher_id, "teacher")
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        _check_course_teacher(connection, academy_id, course_id, teacher_id)
        _check_teacher_clash(connection, teacher_id, clean)
        cursor = connection.execute(
            """
            INSERT INTO batches (
                course_id, teacher_id, name, days, start_time, end_time,
                start_date, end_date, capacity
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                course_id, teacher_id, clean["name"], clean["days"],
                clean["start_time"], clean["end_time"], clean["start_date"],
                clean["end_date"], clean["capacity"],
            ),
        )
        connection.commit()
        return cursor.lastrowid
    except (NotFoundError, ValidationError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()


def update_batch(
    academy_id, batch_id, course_id, teacher_id, name, days, start_time,
    end_time, start_date, end_date, capacity,
):
    """Update an academy batch while excluding it from clash checks."""
    clean = _clean_batch(name, days, start_time, end_time, start_date, end_date, capacity)
    course_id = _positive_integer(course_id, "course")
    teacher_id = _positive_integer(teacher_id, "teacher")
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            """
            SELECT batches.id
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            WHERE batches.id = ? AND courses.academy_id = ?
            """,
            (batch_id, academy_id),
        ).fetchone()
        if current is None:
            raise NotFoundError("Batch not found in your academy. Choose one from your batch list.")
        _check_course_teacher(connection, academy_id, course_id, teacher_id)
        _check_teacher_clash(connection, teacher_id, clean, exclude_batch_id=batch_id)
        enrolled = connection.execute(
            """
            SELECT COUNT(*) AS total
            FROM enrollments
            WHERE batch_id = ? AND status IN ('pending', 'active')
            """,
            (batch_id,),
        ).fetchone()["total"]
        if clean["capacity"] < enrolled:
            raise ValidationError(
                f"Capacity cannot be lower than the {enrolled} pending or active enrollments."
            )
        connection.execute(
            """
            UPDATE batches
            SET course_id = ?, teacher_id = ?, name = ?, days = ?, start_time = ?,
                end_time = ?, start_date = ?, end_date = ?, capacity = ?
            WHERE id = ?
            """,
            (
                course_id, teacher_id, clean["name"], clean["days"],
                clean["start_time"], clean["end_time"], clean["start_date"],
                clean["end_date"], clean["capacity"], batch_id,
            ),
        )
        connection.commit()
    except (NotFoundError, ValidationError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()


def close_batch(academy_id, batch_id):
    """Close a batch belonging to the academy without deleting its history."""
    connection = get_connection()
    try:
        cursor = connection.execute(
            """
            UPDATE batches
            SET closed = 1
            WHERE id = ? AND course_id IN (
                SELECT id FROM courses WHERE academy_id = ?
            )
            """,
            (batch_id, academy_id),
        )
        if cursor.rowcount == 0:
            raise NotFoundError("Batch not found in your academy. Choose one from your batch list.")
        connection.commit()
    except (NotFoundError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()


def _check_course_teacher(connection, academy_id, course_id, teacher_id):
    """Require an available course and an active teacher on this academy."""
    course = connection.execute(
        "SELECT id FROM courses WHERE id = ? AND academy_id = ? AND available = 1",
        (course_id, academy_id),
    ).fetchone()
    if course is None:
        raise NotFoundError("Available course not found in your academy. Choose one from your course list.")
    teacher = connection.execute(
        """
        SELECT users.id
        FROM academy_staff
        JOIN users ON users.id = academy_staff.user_id
        WHERE academy_staff.academy_id = ?
            AND users.id = ?
            AND users.role = 'teacher'
            AND users.status = 'active'
        """,
        (academy_id, teacher_id),
    ).fetchone()
    if teacher is None:
        raise ValidationError("Choose an active teacher from your academy's staff list.")


def _check_teacher_clash(connection, teacher_id, clean, exclude_batch_id=None):
    """Reject overlapping days, times, and date ranges across all academies."""
    rows = connection.execute(
        """
        SELECT batches.id, batches.days, batches.start_time, batches.end_time,
               batches.start_date, batches.end_date
        FROM batches
        WHERE batches.teacher_id = ?
            AND date(batches.end_date) >= date('now', 'localtime')
            AND batches.start_date <= ?
            AND batches.end_date >= ?
            AND (? IS NULL OR batches.id != ?)
        """,
        (
            teacher_id, clean["end_date"], clean["start_date"],
            exclude_batch_id, exclude_batch_id,
        ),
    ).fetchall()
    for row in rows:
        if times_overlap(
            clean["days"], clean["start_time"], clean["end_time"],
            row["days"], row["start_time"], row["end_time"],
        ):
            raise ValidationError(
                "This teacher already has a batch on overlapping days, times, and dates."
            )


def _clean_batch(name, days, start_time, end_time, start_date, end_date, capacity):
    """Validate and normalize batch fields."""
    clean_name = _required(name, "batch name", 100)
    clean_days = _clean_days(days)
    _validate_time_range(clean_days, start_time, end_time)
    clean_start = _clean_date(start_date, "start date")
    clean_end = _clean_date(end_date, "end date")
    if clean_start > clean_end:
        raise ValidationError("The end date must be on or after the start date.")
    clean_capacity = _positive_integer(capacity, "capacity")
    return {
        "name": clean_name,
        "days": clean_days,
        "start_time": start_time.strip(),
        "end_time": end_time.strip(),
        "start_date": clean_start,
        "end_date": clean_end,
        "capacity": clean_capacity,
    }


def _required(value, label, limit):
    """Return trimmed required text within its field limit."""
    clean = "" if value is None else str(value).strip()
    if not clean:
        raise ValidationError(f"Enter a {label}.")
    if len(clean) > limit:
        raise ValidationError(f"Use a {label} of {limit} characters or fewer.")
    return clean


def _clean_days(days):
    """Normalize a comma-separated selection of weekdays."""
    parts = [] if days is None else [part.strip() for part in str(days).split(",")]
    selected = [day for day in _DAYS if day in parts]
    if not selected or len(selected) != len([part for part in parts if part]):
        raise ValidationError("Choose one or more valid weekdays.")
    return ",".join(selected)


def _validate_time_range(days, start_time, end_time):
    """Validate both clock values and require a positive interval."""
    for value in (start_time, end_time):
        text = "" if value is None else str(value).strip()
        if (
            len(text) != 5
            or text[2] != ":"
            or not text.isascii()
            or not text[:2].isdigit()
            or not text[3:].isdigit()
        ):
            raise ValidationError("Enter times as HH:MM, for example 15:00.")
    times_overlap(days, start_time, end_time, days, start_time, end_time)


def _clean_date(value, label):
    """Accept an exact ISO calendar date."""
    try:
        text = str(value).strip()
        parsed = datetime.date.fromisoformat(text)
        if parsed.isoformat() != text:
            raise ValueError
        return text
    except (TypeError, ValueError):
        raise ValidationError(f"Enter the {label} as YYYY-MM-DD.") from None


def _positive_integer(value, label):
    """Parse a positive integer."""
    text = "" if value is None else str(value).strip()
    if not text.isascii() or not text.isdigit():
        raise ValidationError(f"Enter a whole-number {label}.")
    try:
        number = int(text)
    except (TypeError, ValueError):
        raise ValidationError(f"Enter a whole-number {label}.") from None
    if number < 1:
        raise ValidationError(f"The {label} must be at least 1.")
    return number
