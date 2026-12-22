"""Tests for academy batch services."""

import pytest

from app.database import get_connection, init_db
from app.errors import NotFoundError
from app.services.catalog import get_batch, seats_left


@pytest.fixture
def database(tmp_path, monkeypatch):
    """Create an isolated test database."""
    db_file = tmp_path / "batches.db"
    monkeypatch.setenv("ACADEMYHUB_DB", str(db_file))
    init_db()
    return db_file


def _insert_user(connection, name, role):
    """Insert a minimal account and return its id."""
    cursor = connection.execute(
        "INSERT INTO users (name, role) VALUES (?, ?)",
        (name, role),
    )
    return cursor.lastrowid


def _insert_batch(connection, capacity, academy_status="approved"):
    """Insert the related academy, course, and batch test records."""
    admin_id = _insert_user(connection, "Academy Admin", "academy_admin")
    teacher_id = _insert_user(connection, "Teacher", "teacher")
    academy_id = connection.execute(
        """
        INSERT INTO academies (
            admin_id, name, area, city, address, contact, email, programs,
            description, working_hours, status
        )
        VALUES (?, 'Test Academy', 'Area', 'Peshawar', 'Address', '03000000000',
                'academy@example.test', 'Arts', 'Description', 'Weekdays', ?)
        """,
        (admin_id, academy_status),
    ).lastrowid
    course_id = connection.execute(
        """
        INSERT INTO courses (
            academy_id, name, description, program, level, fee, duration_weeks
        )
        VALUES (?, 'Test Course', 'Description', 'Arts', '9th', 1000, 10)
        """,
        (academy_id,),
    ).lastrowid
    batch_id = connection.execute(
        """
        INSERT INTO batches (
            course_id, teacher_id, name, days, start_time, end_time,
            start_date, end_date, capacity
        )
        VALUES (?, ?, 'Test Batch', 'Mon,Wed', '15:00', '16:00',
                '2026-01-01', '2026-12-31', ?)
        """,
        (course_id, teacher_id, capacity),
    ).lastrowid
    return batch_id


def _insert_enrollment(connection, batch_id, status):
    """Insert one enrollment with the requested seat-counting status."""
    student_id = _insert_user(connection, f"Student {status}", "student")
    connection.execute(
        """
        INSERT INTO enrollments (student_id, batch_id, status, created_at)
        VALUES (?, ?, ?, '2026-01-01 12:00:00')
        """,
        (student_id, batch_id, status),
    )


def test_seats_left_counts_pending_and_active_only(database):
    """Pending and active holds consume seats; cancelled records do not."""
    connection = get_connection()
    try:
        batch_id = _insert_batch(connection, 4)
        _insert_enrollment(connection, batch_id, "pending")
        _insert_enrollment(connection, batch_id, "active")
        _insert_enrollment(connection, batch_id, "cancelled")
        connection.commit()
        assert seats_left(connection, batch_id) == 2
    finally:
        connection.close()


def test_seats_left_returns_capacity_when_batch_is_empty(database):
    """An empty batch has all its capacity available."""
    connection = get_connection()
    try:
        batch_id = _insert_batch(connection, 7)
        connection.commit()
        assert seats_left(connection, batch_id) == 7
    finally:
        connection.close()


def test_seats_left_rejects_a_missing_batch(database):
    """A missing batch raises a clear not-found error."""
    connection = get_connection()
    try:
        with pytest.raises(NotFoundError, match="Choose an existing batch"):
            seats_left(connection, 999)
    finally:
        connection.close()


def test_get_batch_returns_joined_catalog_details(database):
    """A batch lookup returns its teacher, course, and academy fields."""
    connection = get_connection()
    try:
        batch_id = _insert_batch(connection, 7)
        connection.commit()
    finally:
        connection.close()

    assert get_batch(batch_id) == {
        "id": batch_id,
        "name": "Test Batch",
        "days": "Mon,Wed",
        "start_time": "15:00",
        "end_time": "16:00",
        "start_date": "2026-01-01",
        "end_date": "2026-12-31",
        "capacity": 7,
        "closed": 0,
        "teacher_id": 2,
        "teacher_name": "Teacher",
        "course_id": 1,
        "course_name": "Test Course",
        "fee": 1000,
        "available": 1,
        "academy_id": 1,
        "academy_name": "Test Academy",
        "academy_status": "approved",
    }


def test_get_batch_rejects_a_missing_batch(database):
    """A missing batch raises a clear not-found error."""
    with pytest.raises(NotFoundError, match="Choose an existing batch"):
        get_batch(999)
