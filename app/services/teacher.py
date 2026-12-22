"""Teacher schedules and class details."""

from app.database import get_connection
from app.errors import NotAllowedError
from app.services.enrollment import list_batch_students
from app.utils import current_time


def get_teacher_batches(teacher_id):
    """Return this teacher's batches that have not ended yet."""
    if teacher_id is None:
        return []
    today = current_time()[:10]
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT batches.id AS batch_id, academies.id AS academy_id,
                   academies.name AS academy_name, courses.name AS course_name,
                   batches.name AS batch_name, batches.days,
                   batches.start_time, batches.end_time
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            WHERE batches.teacher_id = ? AND batches.end_date >= ?
            ORDER BY batches.start_time
            """,
            (teacher_id, today),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def get_class_details(teacher_id, batch_id):
    """Return one of this teacher's classes with its active students."""
    mine = [batch for batch in get_teacher_batches(teacher_id) if batch["batch_id"] == batch_id]
    if not mine:
        raise NotAllowedError("You can only open your own classes.", logged_in=True)
    students = [row for row in list_batch_students(batch_id) if row["status"] == "active"]
    return {"batch": mine[0], "students": students}


def group_by_day(enrollments):
    """Group active enrollments by weekday for the student timetable."""
    order = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    table = {day: [] for day in order}
    for row in enrollments:
        if row["status"] != "active":
            continue
        for day in str(row["days"]).split(","):
            if day.strip() in table:
                table[day.strip()].append(row)
    return {day: sorted(rows, key=lambda item: item["start_time"])
            for day, rows in table.items() if rows}

