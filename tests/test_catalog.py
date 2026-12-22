"""Tests for public academy and course browsing."""

import datetime

import pytest
from fastapi.testclient import TestClient

from app.database import get_connection, init_db


@pytest.fixture
def catalog_client(tmp_path, monkeypatch):
    """Create an isolated database and public-page client."""
    monkeypatch.setenv("ACADEMYHUB_DB", str(tmp_path / "catalog.db"))
    init_db()
    from app.main import app

    return TestClient(app)


def _insert_academy(connection, name, status, available=1):
    """Insert an academy and course, returning both ids."""
    admin_id = connection.execute(
        "INSERT INTO users (name, role) VALUES (?, 'academy_admin')",
        (f"{name} Admin",),
    ).lastrowid
    academy_id = connection.execute(
        """
        INSERT INTO academies (
            admin_id, name, area, city, address, contact, email, programs,
            description, working_hours, status
        )
        VALUES (?, ?, 'Hayatabad', 'Peshawar', 'Test address', '03000000000',
                'academy@example.test', 'Arts', 'Test description', 'Weekdays', ?)
        """,
        (admin_id, name, status),
    ).lastrowid
    course_id = connection.execute(
        """
        INSERT INTO courses (
            academy_id, name, description, program, level, fee, duration_weeks, available
        )
        VALUES (?, 'Test Course', 'Course details', 'Arts', '9th', 1000, 10, ?)
        """,
        (academy_id, available),
    ).lastrowid
    return academy_id, course_id


def test_public_academy_pages_show_approved_only(catalog_client):
    """The listing and direct academy URL hide every unapproved status."""
    connection = get_connection()
    try:
        approved_id, _ = _insert_academy(connection, "Approved Academy", "approved")
        pending_id, _ = _insert_academy(connection, "Pending Academy", "pending")
        connection.commit()
    finally:
        connection.close()

    listing = catalog_client.get("/academies")
    assert listing.status_code == 200
    assert "Approved Academy" in listing.text
    assert "Pending Academy" not in listing.text
    assert catalog_client.get(f"/academies/{approved_id}").status_code == 200
    assert catalog_client.get(f"/academies/{pending_id}").status_code == 404


def test_public_course_page_hides_course_from_unapproved_academy(catalog_client):
    """A direct course URL cannot bypass its academy's pending status."""
    connection = get_connection()
    try:
        _, course_id = _insert_academy(connection, "Pending Academy", "pending")
        connection.commit()
    finally:
        connection.close()

    response = catalog_client.get(f"/courses/{course_id}")
    assert response.status_code == 404


def test_public_apis_filter_academies_and_courses(catalog_client):
    """API listings exclude unapproved academies and unavailable courses."""
    connection = get_connection()
    try:
        approved_id, visible_course = _insert_academy(
            connection, "Approved Academy", "approved"
        )
        _, hidden_course = _insert_academy(
            connection, "Pending Academy", "pending"
        )
        second_approved_id, unavailable_course = _insert_academy(
            connection, "Second Approved Academy", "approved", available=0
        )
        connection.commit()
    finally:
        connection.close()

    academies = catalog_client.get("/api/academies")
    assert {row["id"] for row in academies.json()} == {
        approved_id,
        second_approved_id,
    }
    courses = catalog_client.get("/api/courses")
    course_ids = {row["id"] for row in courses.json()}
    assert visible_course in course_ids
    assert hidden_course not in course_ids
    assert unavailable_course not in course_ids
    assert catalog_client.get(f"/api/academies/{approved_id}").status_code == 200
    assert catalog_client.get("/api/academies/2").status_code == 404
    assert catalog_client.get(f"/api/courses/{hidden_course}").status_code == 404


def test_course_page_and_api_show_only_public_course_batches(catalog_client):
    """Public course schedules count pending seats and retain closed state."""
    connection = get_connection()
    try:
        _, course_id = _insert_academy(
            connection, "Approved Academy", "approved"
        )
        teacher_id = connection.execute(
            "INSERT INTO users (name, role) VALUES ('Teacher', 'teacher')"
        ).lastrowid
        today = datetime.date.today().isoformat()
        batch_id = connection.execute(
            """
            INSERT INTO batches (
                course_id, teacher_id, name, days, start_time, end_time,
                start_date, end_date, capacity, closed
            ) VALUES (?, ?, 'Today batch', 'Mon', '10:00', '11:00',
                      ?, ?, 2, 1)
            """,
            (course_id, teacher_id, today, today),
        ).lastrowid
        student_id = connection.execute(
            "INSERT INTO users (name, role) VALUES ('Student', 'student')"
        ).lastrowid
        connection.execute(
            """
            INSERT INTO enrollments (student_id, batch_id, status, created_at)
            VALUES (?, ?, 'pending', '2026-01-01 10:00:00')
            """,
            (student_id, batch_id),
        )
        connection.commit()
    finally:
        connection.close()

    page = catalog_client.get(f"/courses/{course_id}")
    assert page.status_code == 200
    assert "Today batch" in page.text
    batches = catalog_client.get(f"/api/courses/{course_id}/batches")
    assert batches.status_code == 200
    assert batches.json()[0]["seats_left"] == 1
    assert batches.json()[0]["closed"] == 1
    assert catalog_client.get("/api/courses/99999/batches").status_code == 404
