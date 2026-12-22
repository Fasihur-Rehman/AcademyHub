"""Tests for 24-hour hold expiry, seat reservation, and enrollment routes."""

import datetime

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.errors import NotFoundError, ValidationError
from app.main import create_app
from app.services import enrollment as enrollment_service
from app.services.accounts import create_user
from app.utils import current_time

CLEAR_ORDER = (
    "notifications",
    "audit_log",
    "receipts",
    "refunds",
    "payments",
    "enrollments",
    "batches",
    "courses",
    "academy_staff",
    "academies",
    "notices",
    "users",
)


@pytest.fixture(autouse=True)
def reset_db():
    """Start each test with an empty schema in the temporary test database."""
    init_db()
    connection = get_connection()
    try:
        for table in CLEAR_ORDER:
            connection.execute(f"DELETE FROM {table}")
        connection.commit()
    finally:
        connection.close()


def _hours_ago(hours):
    """Return a timestamp string shifted back from now."""
    now = datetime.datetime.strptime(current_time(), "%Y-%m-%d %H:%M:%S")
    return (now - datetime.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")


def _make_sample_world(academy_status="approved", available=1, closed=0):
    """Insert one admin, teacher, student, academy, course, and batch."""
    admin_id = create_user("Admin One", "admin@test.com", "03001111111", "Pass1234", "academy_admin")
    teacher_id = create_user("Teacher One", "teach@test.com", "03002222222", "Pass1234", "teacher")
    student_id = create_user("Student One", "stud@test.com", "03003333333", "Pass1234", "student")
    connection = get_connection()
    try:
        academy_id = connection.execute(
            """
            INSERT INTO academies
                (admin_id, name, area, city, address, contact, email,
                 programs, description, working_hours, status)
            VALUES (?, 'City Academy', 'Hayatabad', 'Peshawar', 'Phase 3',
                    '0915551234', 'info@city.pk', 'Computer Science',
                    'Coaching center', '09:00-20:00', ?)
            """,
            (admin_id, academy_status),
        ).lastrowid
        course_id = connection.execute(
            """
            INSERT INTO courses
                (academy_id, name, description, program, level, fee, duration_weeks, available)
            VALUES (?, 'Programming Fundamentals', 'Intro course', 'Computer Science',
                    '1st Year', 5000, 12, ?)
            """,
            (academy_id, available),
        ).lastrowid
        batch_id = _add_batch(
            connection, course_id, teacher_id, "Morning A", "Mon,Wed,Fri", "15:00", "16:30", closed
        )
        connection.commit()
    finally:
        connection.close()
    return {
        "admin_id": admin_id,
        "teacher_id": teacher_id,
        "student_id": student_id,
        "academy_id": academy_id,
        "course_id": course_id,
        "batch_id": batch_id,
    }


def _add_batch(connection, course_id, teacher_id, name, days, start_time, end_time, closed=0):
    """Insert one batch row inside the caller's connection."""
    return connection.execute(
        """
        INSERT INTO batches
            (course_id, teacher_id, name, days, start_time, end_time,
             start_date, end_date, capacity, closed)
        VALUES (?, ?, ?, ?, ?, ?, '2026-01-05', '2026-03-30', 30, ?)
        """,
        (course_id, teacher_id, name, days, start_time, end_time, closed),
    ).lastrowid


def _insert_enrollment(student_id, batch_id, status, created_at):
    """Insert an enrollment with a chosen timestamp and return its id."""
    connection = get_connection()
    try:
        eid = connection.execute(
            """
            INSERT INTO enrollments (student_id, batch_id, status, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (student_id, batch_id, status, created_at),
        ).lastrowid
        connection.commit()
        return eid
    finally:
        connection.close()


def _insert_payment(enrollment_id, status):
    """Insert a payment row linked to an enrollment."""
    connection = get_connection()
    try:
        connection.execute(
            """
            INSERT INTO payments (enrollment_id, amount, method, status, created_at)
            VALUES (?, 5000, 'jazzcash', ?, ?)
            """,
            (enrollment_id, status, current_time()),
        )
        connection.commit()
    finally:
        connection.close()


def _enrollment_row(enrollment_id):
    """Fetch one enrollment row by id."""
    connection = get_connection()
    try:
        return connection.execute(
            "SELECT status, cancel_reason FROM enrollments WHERE id = ?",
            (enrollment_id,),
        ).fetchone()
    finally:
        connection.close()


def _notification_count(user_id):
    """Return how many notifications were saved for a user."""
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM notifications WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        return row["total"]
    finally:
        connection.close()


def _build_client():
    """Create a TestClient with a test-only session setter route."""
    app = create_app()

    @app.get("/_test/login/{user_id}")
    def _test_login(request: Request, user_id: int):
        request.session["user_id"] = user_id
        request.session["session_version"] = 0
        request.session["last_seen"] = current_time()
        return {"ok": True}

    return TestClient(app)


def test_expire_old_holds_rules():
    """Expire stale pending holds unless paid/active or holding unconfirmed payment."""
    world = _make_sample_world()
    old = _hours_ago(25)
    fresh = _hours_ago(23)

    expired_plain = _insert_enrollment(world["student_id"], world["batch_id"], "pending", old)
    expired_declined = _insert_enrollment(world["student_id"], world["batch_id"], "pending", old)
    _insert_payment(expired_declined, "declined")
    kept_unconfirmed = _insert_enrollment(world["student_id"], world["batch_id"], "pending", old)
    _insert_payment(kept_unconfirmed, "unconfirmed")
    kept_fresh = _insert_enrollment(world["student_id"], world["batch_id"], "pending", fresh)
    kept_active = _insert_enrollment(world["student_id"], world["batch_id"], "active", old)

    connection = get_connection()
    try:
        count = enrollment_service.expire_old_holds(connection)
        connection.commit()
    finally:
        connection.close()

    assert count == 2
    assert _enrollment_row(expired_plain)["status"] == "cancelled"
    assert _enrollment_row(expired_declined)["status"] == "cancelled"
    assert _enrollment_row(kept_unconfirmed)["status"] == "pending"
    assert _enrollment_row(kept_fresh)["status"] == "pending"
    assert _enrollment_row(kept_active)["status"] == "active"


def test_create_enrollment_creates_pending_hold_and_notification():
    """Successful enrollment saves a pending row and writes one notification."""
    world = _make_sample_world()
    eid = enrollment_service.create_enrollment(world["student_id"], world["batch_id"])
    assert eid > 0
    assert _enrollment_row(eid)["status"] == "pending"
    assert _notification_count(world["student_id"]) == 1


def test_create_enrollment_expires_old_hold_and_blocks_duplicate():
    """Stale hold is cancelled before checking duplicates; active duplicate fails."""
    world = _make_sample_world()
    old_id = _insert_enrollment(world["student_id"], world["batch_id"], "pending", _hours_ago(25))
    new_id = enrollment_service.create_enrollment(world["student_id"], world["batch_id"])
    assert new_id != old_id
    assert _enrollment_row(old_id)["status"] == "cancelled"
    with pytest.raises(ValidationError, match="already have"):
        enrollment_service.create_enrollment(world["student_id"], world["batch_id"])


def test_create_enrollment_timetable_clash_and_adjacent_batches():
    """Overlapping times fail naming the course; back-to-back and other days pass."""
    world = _make_sample_world()
    connection = get_connection()
    try:
        clash_id = _add_batch(
            connection, world["course_id"], world["teacher_id"], "Clash B", "Wed,Sat", "16:00", "17:30"
        )
        adjacent_id = _add_batch(
            connection, world["course_id"], world["teacher_id"], "Next C", "Mon,Wed,Fri", "16:30", "18:00"
        )
        other_day_id = _add_batch(
            connection, world["course_id"], world["teacher_id"], "Tue D", "Tue,Thu", "15:00", "16:30"
        )
        connection.commit()
    finally:
        connection.close()

    enrollment_service.create_enrollment(world["student_id"], world["batch_id"])
    with pytest.raises(ValidationError, match="Programming Fundamentals"):
        enrollment_service.create_enrollment(world["student_id"], clash_id)
    assert enrollment_service.create_enrollment(world["student_id"], adjacent_id) > 0
    assert enrollment_service.create_enrollment(world["student_id"], other_day_id) > 0


def test_create_enrollment_full_batch_uses_seats_left(monkeypatch):
    """Zero free seats from catalog.seats_left blocks enrollment."""
    world = _make_sample_world()
    monkeypatch.setattr(enrollment_service, "seats_left", lambda conn, bid: 0)
    with pytest.raises(ValidationError, match="no free seats"):
        enrollment_service.create_enrollment(world["student_id"], world["batch_id"])


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"academy_status": "pending"}, "not currently accepting"),
        ({"available": 0}, "no longer available"),
        ({"closed": 1}, "closed"),
    ],
)
def test_create_enrollment_rejects_unopen_batch(kwargs, expected):
    """Unapproved academy, unavailable course, or closed batch cannot enroll."""
    world = _make_sample_world(**kwargs)
    with pytest.raises(ValidationError, match=expected):
        enrollment_service.create_enrollment(world["student_id"], world["batch_id"])


def test_create_enrollment_invalid_ids_and_missing_batch():
    """Reject bad ids, non-students, and nonexistent batches."""
    world = _make_sample_world()
    with pytest.raises(ValidationError):
        enrollment_service.create_enrollment(world["student_id"], 0)
    with pytest.raises(ValidationError):
        enrollment_service.create_enrollment(True, world["batch_id"])
    with pytest.raises(ValidationError, match="Only student"):
        enrollment_service.create_enrollment(world["teacher_id"], world["batch_id"])
    with pytest.raises(NotFoundError):
        enrollment_service.create_enrollment(world["student_id"], 99999)


def test_enrollment_routes_auth_and_prg_flow():
    """Routes redirect guests, block teachers, confirm holds, and hide other holds."""
    world = _make_sample_world()
    other_student = create_user("Student Two", "stud2@test.com", "03004444444", "Pass1234", "student")
    client = _build_client()

    guest = client.get(f"/enroll/{world['batch_id']}", follow_redirects=False)
    assert guest.status_code == 303
    assert guest.headers["location"] == "/login"

    client.get(f"/_test/login/{world['teacher_id']}")
    assert client.get(f"/enroll/{world['batch_id']}").status_code == 403

    client.get(f"/_test/login/{world['student_id']}")
    page = client.get(f"/enroll/{world['batch_id']}")
    assert page.status_code == 200
    assert "Programming Fundamentals" in page.text
    assert "Confirm 24-hour hold" in page.text

    post = client.post(f"/enroll/{world['batch_id']}", follow_redirects=False)
    assert post.status_code == 303
    redirect_url = post.headers["location"]
    assert f"/enroll/{world['batch_id']}?enrolled=" in redirect_url

    done = client.get(redirect_url)
    assert done.status_code == 200
    assert "Seat held for 24 hours" in done.text

    dup = client.post(f"/enroll/{world['batch_id']}")
    assert dup.status_code == 400
    assert "already have" in dup.text

    client.get(f"/_test/login/{other_student}")
    peek = client.get(redirect_url)
    assert peek.status_code == 200
    assert "Seat held for 24 hours" not in peek.text