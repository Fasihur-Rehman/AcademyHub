"""Tests for academy course management."""

import pytest
from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.errors import ValidationError
from app.services.accounts import create_user
from app.services.catalog import create_course, remove_course, update_course


@pytest.fixture
def database(tmp_path, monkeypatch):
    """Create an isolated course-management database."""
    monkeypatch.setenv("ACADEMYHUB_DB", str(tmp_path / "courses.db"))
    init_db()
    return tmp_path / "courses.db"


def _insert_academy(connection, admin_id, status="approved"):
    """Insert a test academy owned by the supplied account."""
    return connection.execute(
        """
        INSERT INTO academies (
            admin_id, name, area, city, address, contact, email, programs,
            description, working_hours, status
        )
        VALUES (?, 'Course Academy', 'Area', 'Peshawar', 'Address',
                '03000000000', 'course@example.test', 'Arts',
                'Description', 'Weekdays', ?)
        """,
        (admin_id, status),
    ).lastrowid


def _course_values(**overrides):
    """Return one valid course form."""
    values = {
        "name": "  Drawing  ",
        "description": " Introductory class ",
        "program": "Arts",
        "level": "9th",
        "fee": "0",
        "duration_weeks": "8",
    }
    values.update(overrides)
    return values


def test_create_and_update_course_validate_and_normalize(database):
    """Course text is trimmed and numeric/range validation is enforced."""
    admin_id = create_user("Admin", "admin@example.test", "03000000001", "password1", "academy_admin")
    connection = get_connection()
    try:
        academy_id = _insert_academy(connection, admin_id)
        connection.commit()
    finally:
        connection.close()

    course_id = create_course(academy_id, **_course_values())
    update_course(academy_id, course_id, **_course_values(name="Drawing II", fee="2500"))
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT name, description, fee, duration_weeks FROM courses WHERE id = ?",
            (course_id,),
        ).fetchone()
    finally:
        connection.close()
    assert tuple(row) == ("Drawing II", "Introductory class", 2500, 8)

    with pytest.raises(ValidationError, match="whole-number fee"):
        create_course(academy_id, **_course_values(fee="1.5"))
    with pytest.raises(ValidationError, match="at least 1"):
        create_course(academy_id, **_course_values(duration_weeks="0"))


def test_remove_course_deletes_empty_batches(database):
    """A course with empty batches removes those batches and itself."""
    admin_id = create_user("Admin", "admin@example.test", "03000000001", "password1", "academy_admin")
    teacher_id = create_user("Teacher", "teacher@example.test", "03000000002", "password1", "teacher")
    connection = get_connection()
    try:
        academy_id = _insert_academy(connection, admin_id)
        course_id = connection.execute(
            """
            INSERT INTO courses (
                academy_id, name, description, program, level, fee, duration_weeks
            ) VALUES (?, 'Drawing', 'Description', 'Arts', '9th', 100, 8)
            """,
            (academy_id,),
        ).lastrowid
        batch_id = connection.execute(
            """
            INSERT INTO batches (
                course_id, teacher_id, name, days, start_time, end_time,
                start_date, end_date, capacity
            ) VALUES (?, ?, 'Empty batch', 'Mon', '10:00', '11:00',
                      '2026-01-01', '2026-12-31', 10)
            """,
            (course_id, teacher_id),
        ).lastrowid
        connection.commit()
    finally:
        connection.close()

    remove_course(academy_id, course_id)
    connection = get_connection()
    try:
        assert connection.execute("SELECT id FROM courses WHERE id = ?", (course_id,)).fetchone() is None
        assert connection.execute("SELECT id FROM batches WHERE id = ?", (batch_id,)).fetchone() is None
    finally:
        connection.close()


def test_remove_course_refuses_any_enrollment(database):
    """A course with enrollment history is kept rather than cascade-deleted."""
    admin_id = create_user("Admin", "admin@example.test", "03000000001", "password1", "academy_admin")
    teacher_id = create_user("Teacher", "teacher@example.test", "03000000002", "password1", "teacher")
    student_id = create_user("Student", "student@example.test", "03000000003", "password1", "student")
    connection = get_connection()
    try:
        academy_id = _insert_academy(connection, admin_id)
        course_id = connection.execute(
            """
            INSERT INTO courses (
                academy_id, name, description, program, level, fee, duration_weeks
            ) VALUES (?, 'Drawing', 'Description', 'Arts', '9th', 100, 8)
            """,
            (academy_id,),
        ).lastrowid
        batch_id = connection.execute(
            """
            INSERT INTO batches (
                course_id, teacher_id, name, days, start_time, end_time,
                start_date, end_date, capacity
            ) VALUES (?, ?, 'Filled batch', 'Mon', '10:00', '11:00',
                      '2026-01-01', '2026-12-31', 10)
            """,
            (course_id, teacher_id),
        ).lastrowid
        connection.execute(
            """
            INSERT INTO enrollments (student_id, batch_id, status, created_at)
            VALUES (?, ?, 'cancelled', '2026-01-01 10:00:00')
            """,
            (student_id, batch_id),
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(ValidationError, match="has enrollments"):
        remove_course(academy_id, course_id)


def test_unapproved_academy_admin_cannot_add_course(database):
    """Direct course-management POSTs are blocked until academy approval."""
    admin_id = create_user("Admin", "admin@example.test", "03000000001", "password1", "academy_admin")
    connection = get_connection()
    try:
        _insert_academy(connection, admin_id, status="pending")
        connection.commit()
    finally:
        connection.close()
    from app.main import app

    client = TestClient(app)
    client.post("/login", data={"email": "admin@example.test", "password": "password1"})
    response = client.post(
        "/academy/courses",
        data={
            "name": "Secret course",
            "description": "Should not be created",
            "program": "Arts",
            "level": "9th",
            "fee": "100",
            "duration_weeks": "8",
        },
    )
    assert response.status_code == 403
    connection = get_connection()
    try:
        assert connection.execute("SELECT id FROM courses").fetchall() == []
    finally:
        connection.close()


def test_approved_admin_course_routes_add_update_and_remove(database):
    """The approved academy course screens exercise the managed lifecycle."""
    admin_id = create_user(
        "Admin", "approved@example.test", "03000000001", "password1", "academy_admin"
    )
    connection = get_connection()
    try:
        _insert_academy(connection, admin_id)
        connection.commit()
    finally:
        connection.close()
    from app.main import app

    client = TestClient(app)
    client.post(
        "/login",
        data={"email": "approved@example.test", "password": "password1"},
    )
    assert client.get("/academy/courses").status_code == 200
    data = {
        "name": "Drawing",
        "description": "Introductory class",
        "program": "Arts",
        "level": "9th",
        "fee": "1000",
        "duration_weeks": "8",
    }
    created = client.post("/academy/courses", data=data)
    assert created.status_code == 200 and "Drawing" in created.text
    connection = get_connection()
    try:
        course_id = connection.execute(
            "SELECT id FROM courses WHERE name = 'Drawing'"
        ).fetchone()["id"]
    finally:
        connection.close()
    updated = client.post(
        f"/academy/courses/{course_id}/update",
        data={**data, "name": "Drawing II"},
    )
    assert updated.status_code == 200 and "Drawing II" in updated.text
    removed = client.post(f"/academy/courses/{course_id}/remove")
    assert removed.status_code == 200 and "No courses have been added" in removed.text
