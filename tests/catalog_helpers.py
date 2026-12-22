"""Shared builders for Haseeb's tests: academies, courses, batches and enrollments."""

import pytest

from app.database import get_connection, init_db


@pytest.fixture
def database(tmp_path, monkeypatch):
    """Create an isolated test database."""
    db_file = tmp_path / "catalog.db"
    monkeypatch.setenv("ACADEMYHUB_DB", str(db_file))
    init_db()
    return str(db_file)


def run_sql(sql, values=()):
    """Run one write statement and return the new row id."""
    connection = get_connection()
    try:
        cursor = connection.execute(sql, values)
        connection.commit()
        return cursor.lastrowid
    finally:
        connection.close()


def add_user(name, role, email=None):
    """Insert a minimal account."""
    return run_sql("INSERT INTO users (name, email, role) VALUES (?, ?, ?)", (name, email, role))


def add_academy(name="City Academy", status="approved", programs="Arts, Engineering", area="Hayatabad"):
    """Insert an academy with its admin and return both ids."""
    admin_id = add_user(f"Admin of {name}", "academy_admin", f"{name.replace(' ', '')}@x.test")
    academy_id = run_sql(
        "INSERT INTO academies (admin_id, name, area, city, address, contact, email, programs, "
        "description, working_hours, status) VALUES (?, ?, ?, 'Peshawar', 'Road 1', '03001112233', "
        "'a@x.test', ?, 'A good academy', '9-5', ?)",
        (admin_id, name, area, programs, status),
    )
    return academy_id, admin_id


def add_teacher(academy_id, name="Teacher One"):
    """Insert a teacher linked to an academy and return the user id."""
    teacher_id = add_user(name, "teacher", f"{name.replace(' ', '')}@x.test")
    run_sql(
        "INSERT INTO academy_staff (academy_id, user_id, qualification, subjects, experience) "
        "VALUES (?, ?, 'MSc Physics', 'Physics', '5 years')",
        (academy_id, teacher_id),
    )
    return teacher_id


def add_course(academy_id, name="Physics", level="1st Year", available=1):
    """Insert a course and return its id."""
    return run_sql(
        "INSERT INTO courses (academy_id, name, description, program, level, fee, duration_weeks, available) "
        "VALUES (?, ?, 'Course text', 'Pre-Medical', ?, 5000, 12, ?)",
        (academy_id, name, level, available),
    )


def add_batch(course_id, teacher_id, name="Morning", days="Mon,Wed", start="15:00", end="16:00",
              start_date="2026-01-01", end_date="2099-12-31", capacity=3):
    """Insert a batch and return its id."""
    return run_sql(
        "INSERT INTO batches (course_id, teacher_id, name, days, start_time, end_time, start_date, "
        "end_date, capacity) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (course_id, teacher_id, name, days, start, end, start_date, end_date, capacity),
    )


def add_enrollment(batch_id, status="active"):
    """Insert a student and an enrollment with this status."""
    student_id = add_user(f"Student {status}", "student")
    return run_sql(
        "INSERT INTO enrollments (student_id, batch_id, status, created_at) VALUES (?, ?, ?, '2026-01-01 10:00:00')",
        (student_id, batch_id, status),
    )


def world(capacity=3):
    """Build one approved academy with a teacher, a course and a batch."""
    academy_id, admin_id = add_academy()
    teacher_id = add_teacher(academy_id)
    course_id = add_course(academy_id)
    batch_id = add_batch(course_id, teacher_id, capacity=capacity)
    return {"academy": academy_id, "admin": admin_id, "teacher": teacher_id,
            "course": course_id, "batch": batch_id}


def batch_form(ids, **changes):
    """Return valid batch form data, with optional changes."""
    data = {"course_id": ids["course"], "teacher_id": ids["teacher"], "name": "Evening",
            "days": "Tue,Thu", "start_time": "17:00", "end_time": "18:00",
            "start_date": "2026-02-01", "end_date": "2026-06-30", "capacity": "10"}
    data.update(changes)
    return data
