"""Rules for batch input and teacher time clashes."""

import datetime

from app.errors import ValidationError
from app.utils import times_overlap

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MAX_CAPACITY = 500


def _parse(text, pattern):
    """Return a datetime for text in the given format, or None."""
    try:
        return datetime.datetime.strptime(str(text).strip(), pattern)
    except ValueError:
        return None


def _check_days(days):
    """Return a problem message for bad days, or None."""
    parts = [part.strip() for part in str(days or "").split(",") if part.strip()]
    if not parts or any(part not in DAY_NAMES for part in parts):
        return "Enter class days from Mon, Tue, Wed, Thu, Fri, Sat, Sun, such as Mon,Wed,Fri."
    return None


def _check_times(start, end):
    """Return a problem message for bad times, or None."""
    first, second = _parse(start, "%H:%M"), _parse(end, "%H:%M")
    if first is None or second is None:
        return "Enter start and end times as HH:MM, such as 15:00."
    if second <= first:
        return "The end time must be later than the start time."
    return None


def _check_dates(start, end):
    """Return a problem message for bad dates, or None."""
    first, second = _parse(start, "%Y-%m-%d"), _parse(end, "%Y-%m-%d")
    if first is None or second is None:
        return "Enter start and end dates as YYYY-MM-DD, such as 2026-01-05."
    if second < first:
        return "The end date cannot be before the start date."
    return None


def _reserved_seats(connection, batch_id):
    """Count pending and active enrollments of a batch."""
    if batch_id is None:
        return 0
    return connection.execute(
        "SELECT COUNT(*) AS total FROM enrollments WHERE batch_id = ? "
        "AND status IN ('pending', 'active')",
        (batch_id,),
    ).fetchone()["total"]


def _check_capacity(connection, capacity, batch_id):
    """Return a problem message for a bad capacity, or None."""
    text = str(capacity).strip()
    if not text.isdigit() or not 1 <= int(text) <= MAX_CAPACITY:
        return f"Enter a capacity from 1 to {MAX_CAPACITY}."
    reserved = _reserved_seats(connection, batch_id)
    if int(text) < reserved:
        return f"Capacity cannot be below the {reserved} students already enrolled or holding a seat."
    return None


def _check_owners(connection, academy_id, data, teachers):
    """Return problem messages for the course and teacher choice."""
    problems = []
    course = connection.execute(
        "SELECT id FROM courses WHERE id = ? AND academy_id = ? AND available = 1",
        (data.get("course_id"), academy_id),
    ).fetchone()
    if course is None:
        problems.append("Choose one of your academy's courses.")
    if str(data.get("teacher_id")) not in [str(teacher["id"]) for teacher in teachers]:
        problems.append("Choose a teacher from your academy.")
    return problems


def clean_batch(connection, academy_id, data, teachers, batch_id=None):
    """Return clean batch values, or raise ValidationError listing every problem."""
    problems = _check_owners(connection, academy_id, data, teachers)
    if not str(data.get("name", "")).strip():
        problems.append("Enter a batch name.")
    checks = (
        _check_days(data.get("days")),
        _check_times(data.get("start_time"), data.get("end_time")),
        _check_dates(data.get("start_date"), data.get("end_date")),
        _check_capacity(connection, data.get("capacity", ""), batch_id),
    )
    problems.extend(message for message in checks if message)
    if problems:
        raise ValidationError(" ".join(problems))
    clean = {key: str(data[key]).strip() for key in (
        "name", "days", "start_time", "end_time", "start_date", "end_date")}
    clean["course_id"] = int(data["course_id"])
    clean["teacher_id"] = int(data["teacher_id"])
    clean["capacity"] = int(str(data["capacity"]).strip())
    return clean


def find_clash(connection, clean, batch_id=None):
    """Raise ValidationError when the teacher already has an overlapping class."""
    rows = connection.execute(
        "SELECT batches.id, batches.name, batches.days, batches.start_time, "
        "batches.end_time, courses.name AS course_name FROM batches "
        "JOIN courses ON courses.id = batches.course_id "
        "WHERE batches.teacher_id = ? AND batches.id != ? "
        "AND batches.start_date <= ? AND batches.end_date >= ?",
        (clean["teacher_id"], batch_id or 0, clean["end_date"], clean["start_date"]),
    ).fetchall()
    for row in rows:
        if times_overlap(clean["days"], clean["start_time"], clean["end_time"],
                         row["days"], row["start_time"], row["end_time"]):
            raise ValidationError(
                f"This teacher already teaches {row['course_name']} - {row['name']} "
                f"({row['days']} {row['start_time']}-{row['end_time']}) at that time. "
                "Choose another time or teacher."
            )
