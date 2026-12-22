"""Tests for academy batch management and clash prevention."""

import datetime

import pytest
from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.errors import ValidationError
from app.services.accounts import create_user
from app.services.batches import close_batch, create_batch, update_batch


@pytest.fixture
def database(tmp_path, monkeypatch):
    """Create an isolated batch-management database."""
    monkeypatch.setenv("ACADEMYHUB_DB", str(tmp_path / "managed-batches.db"))
    init_db()
    return tmp_path / "managed-batches.db"


def _academy(connection, name, admin_id):
    """Insert an approved academy and a course."""
    academy_id = connection.execute(
        """
        INSERT INTO academies (
            admin_id, name, area, city, address, contact, email, programs,
            description, working_hours, status
        )
        VALUES (?, ?, 'Area', 'Peshawar', 'Address', '03000000000',
                ?, 'Arts', 'Description', 'Weekdays', 'approved')
        """,
        (admin_id, name, f"{name.replace(' ', '').lower()}@example.test"),
    ).lastrowid
    course_id = connection.execute(
        """
        INSERT INTO courses (
            academy_id, name, description, program, level, fee, duration_weeks
        )
        VALUES (?, 'Arts course', 'Description', 'Arts', '9th', 100, 8)
        """,
        (academy_id,),
    ).lastrowid
    return academy_id, course_id


def _schedule(start_date=None, end_date=None, **overrides):
    """Return one valid batch payload using a current date range."""
    today = datetime.date.today()
    values = {
        "name": "Morning batch",
        "days": "Mon,Wed",
        "start_time": "10:00",
        "end_time": "11:00",
        "start_date": _date_text(start_date or today),
        "end_date": _date_text(end_date or today + datetime.timedelta(days=14)),
        "capacity": 10,
    }
    values.update(overrides)
    return values


def _date_text(value):
    """Keep test-supplied malformed date strings available for validation."""
    return value.isoformat() if isinstance(value, datetime.date) else value


def _two_academies(connection):
    """Create two academies, courses, and a shared teacher."""
    teacher_id = connection.execute(
        "INSERT INTO users (name, email, role) VALUES (?, ?, 'teacher')",
        ("Teacher", "teacher@example.test"),
    ).lastrowid
    results = []
    for name in ("First Academy", "Second Academy"):
        admin_id = connection.execute(
            "INSERT INTO users (name, email, role) VALUES (?, ?, 'academy_admin')",
            (name + " Admin", name.replace(" ", "").lower() + "@example.test"),
        ).lastrowid
        academy_id, course_id = _academy(connection, name, admin_id)
        connection.execute(
            "INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)",
            (academy_id, teacher_id),
        )
        results.append((academy_id, course_id))
    return teacher_id, results


def test_teacher_clash_checks_other_academies_and_closed_batches(database):
    """A closed batch through today still clashes across academy boundaries."""
    connection = get_connection()
    try:
        teacher_id, ((first_academy, first_course), (second_academy, second_course)) = (
            _two_academies(connection)
        )
        connection.commit()
    finally:
        connection.close()

    schedule = _schedule()
    batch_id = create_batch(
        first_academy, first_course, teacher_id, **schedule
    )
    close_batch(first_academy, batch_id)
    with pytest.raises(ValidationError, match="already has a batch"):
        create_batch(second_academy, second_course, teacher_id, **schedule)


def test_update_excludes_edited_batch_and_keeps_capacity_atomic(database):
    """An unchanged schedule is allowed, but capacity cannot undercut seats."""
    connection = get_connection()
    try:
        teacher_id, ((academy_id, course_id), _) = _two_academies(connection)
        student_ids = [
            connection.execute(
                "INSERT INTO users (name, email, role) VALUES (?, ?, 'student')",
                (f"Student {index}", f"student{index}@example.test"),
            ).lastrowid
            for index in range(2)
        ]
        connection.commit()
    finally:
        connection.close()

    schedule = _schedule(capacity=4)
    batch_id = create_batch(academy_id, course_id, teacher_id, **schedule)
    connection = get_connection()
    try:
        for student_id in student_ids:
            connection.execute(
                """
                INSERT INTO enrollments (student_id, batch_id, status, created_at)
                VALUES (?, ?, 'active', '2026-01-01 10:00:00')
                """,
                (student_id, batch_id),
            )
        connection.commit()
    finally:
        connection.close()

    update_batch(
        academy_id, batch_id, course_id, teacher_id, **_schedule(capacity=2)
    )
    with pytest.raises(ValidationError, match="Capacity cannot be lower"):
        update_batch(
            academy_id, batch_id, course_id, teacher_id, **_schedule(capacity=1)
        )
    connection = get_connection()
    try:
        saved = connection.execute(
            "SELECT capacity FROM batches WHERE id = ?", (batch_id,)
        ).fetchone()["capacity"]
    finally:
        connection.close()
    assert saved == 2


def test_date_ranges_must_overlap_before_a_clash_is_reported(database):
    """Same weekday and time do not clash when class date ranges do not overlap."""
    connection = get_connection()
    try:
        teacher_id, ((academy_id, course_id), _) = _two_academies(connection)
        connection.commit()
    finally:
        connection.close()
    today = datetime.date.today()
    first_end = today + datetime.timedelta(days=3)
    second_start = today + datetime.timedelta(days=4)
    create_batch(
        academy_id, course_id, teacher_id,
        **_schedule(start_date=today, end_date=first_end),
    )
    created = create_batch(
        academy_id, course_id, teacher_id,
        **_schedule(start_date=second_start, end_date=second_start + datetime.timedelta(days=4)),
    )
    assert created > 0


def test_batch_rejects_noncanonical_times_dates_and_capacity(database):
    """Batch values must match the database's exact time/date/integer formats."""
    connection = get_connection()
    try:
        teacher_id, ((academy_id, course_id), _) = _two_academies(connection)
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(ValidationError, match="HH:MM"):
        create_batch(
            academy_id, course_id, teacher_id, **_schedule(start_time="9:00")
        )
    with pytest.raises(ValidationError, match="YYYY-MM-DD"):
        create_batch(
            academy_id, course_id, teacher_id, **_schedule(start_date="20261201")
        )
    with pytest.raises(ValidationError, match="whole-number capacity"):
        create_batch(
            academy_id, course_id, teacher_id, **_schedule(capacity="1_0")
        )


def test_unapproved_admin_cannot_create_a_batch(database):
    """The direct batch POST is blocked until its academy is approved."""
    admin_id = create_user(
        "Admin", "admin@example.test", "03000000001", "password1", "academy_admin"
    )
    connection = get_connection()
    try:
        academy_id, _ = _academy(connection, "Pending Academy", admin_id)
        connection.execute(
            "UPDATE academies SET status = 'pending' WHERE id = ?", (academy_id,)
        )
        connection.commit()
    finally:
        connection.close()
    from app.main import app

    client = TestClient(app)
    client.post("/login", data={"email": "admin@example.test", "password": "password1"})
    response = client.post(
        "/academy/batches",
        data={
            "course_id": "1",
            "teacher_id": "1",
            **_schedule(),
        },
    )
    assert response.status_code == 403


def test_approved_admin_batch_routes_add_update_and_close(database):
    """The approved academy screens complete the batch lifecycle."""
    admin_id = create_user(
        "Admin", "approved@example.test", "03000000001", "password1", "academy_admin"
    )
    teacher_id = create_user(
        "Teacher", "teacher@example.test", "03000000002", "password1", "teacher"
    )
    connection = get_connection()
    try:
        academy_id, course_id = _academy(connection, "Approved Academy", admin_id)
        connection.execute(
            "INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)",
            (academy_id, teacher_id),
        )
        connection.commit()
    finally:
        connection.close()
    from app.main import app

    client = TestClient(app)
    client.post("/login", data={"email": "approved@example.test", "password": "password1"})
    assert client.get("/academy/batches").status_code == 200
    data = {
        "course_id": str(course_id),
        "teacher_id": str(teacher_id),
        **_schedule(),
    }
    created = client.post("/academy/batches", data=data)
    assert created.status_code == 200 and "Morning batch" in created.text
    connection = get_connection()
    try:
        batch_id = connection.execute(
            "SELECT id FROM batches WHERE course_id = ?", (course_id,)
        ).fetchone()["id"]
    finally:
        connection.close()
    updated = client.post(f"/academy/batches/{batch_id}/update", data=data)
    assert updated.status_code == 200 and "Morning batch" in updated.text
    closed = client.post(f"/academy/batches/{batch_id}/close")
    assert closed.status_code == 200 and "This batch is closed" in closed.text
