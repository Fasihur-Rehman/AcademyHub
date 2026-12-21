"""Tests for Stage 2 enrollment lists, /my-courses, cash desk, and walk-ins."""

import datetime

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.errors import NotAllowedError, NotFoundError, ValidationError
from app.main import create_app
from app.services import payments as payments_service
from app.services.accounts import create_user
from app.services.enrollment import (
    create_enrollment,
    list_batch_students,
    list_student_enrollments,
)
from app.services.payments import (
    get_enrollment_fee_for_academy,
    get_open_academy_batch,
    get_student_receipt_map,
    list_open_academy_batches,
    list_pending_academy_enrollments,
    record_payment,
    save_payment_attempt,
)
from app.utils import current_time
from app.validators import LEVELS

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


def _insert_academy(connection, admin_id, name, status="approved"):
    """Insert an academy row and return its id."""
    return connection.execute(
        """
        INSERT INTO academies
            (admin_id, name, area, city, address, contact, email,
             programs, description, working_hours, status)
        VALUES (?, ?, 'Hayatabad', 'Peshawar', 'Phase 3', '0915551234',
                'info@city.pk', 'Computer Science', 'Coaching center',
                '09:00-20:00', ?)
        """,
        (admin_id, name, status),
    ).lastrowid


def _insert_course_and_batch(
    connection, academy_id, teacher_id, course_name="Programming Fundamentals",
    batch_name="Morning A", available=1, closed=0, fee=5000,
    days="Mon,Wed,Fri", start_time="15:00", end_time="16:30",
):
    """Insert one course and one batch and return (course_id, batch_id)."""
    course_id = connection.execute(
        """
        INSERT INTO courses
            (academy_id, name, description, program, level, fee, duration_weeks, available)
        VALUES (?, ?, 'Intro course', 'Computer Science', '1st Year', ?, 12, ?)
        """,
        (academy_id, course_name, fee, available),
    ).lastrowid
    batch_id = connection.execute(
        """
        INSERT INTO batches
            (course_id, teacher_id, name, days, start_time, end_time,
             start_date, end_date, capacity, closed)
        VALUES (?, ?, ?, ?, ?, ?, '2026-01-05', '2026-03-30', 30, ?)
        """,
        (course_id, teacher_id, batch_name, days, start_time, end_time, closed),
    ).lastrowid
    return course_id, batch_id


def _make_world():
    """Insert one approved academy with admin, desk, teacher, student, and batch."""
    admin_id = create_user("Admin One", "admin@test.com", "03001111111", "Pass1234", "academy_admin")
    desk_id = create_user("Desk One", "desk@test.com", "03001111112", "Pass1234", "front_desk")
    teacher_id = create_user("Teacher One", "teach@test.com", "03002222222", "Pass1234", "teacher")
    student_id = create_user("Student One", "stud@test.com", "03003333333", "Pass1234", "student")

    connection = get_connection()
    try:
        academy_id = _insert_academy(connection, admin_id, "City Academy")
        connection.execute(
            "INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)",
            (academy_id, desk_id),
        )
        course_id, batch_id = _insert_course_and_batch(connection, academy_id, teacher_id)
        connection.commit()
    finally:
        connection.close()

    return {
        "admin_id": admin_id,
        "desk_id": desk_id,
        "teacher_id": teacher_id,
        "student_id": student_id,
        "academy_id": academy_id,
        "course_id": course_id,
        "batch_id": batch_id,
    }


def _add_other_academy(teacher_id):
    """Insert a second academy with its own admin, desk user, course, and batch."""
    other_admin = create_user("Admin Two", "admin2@test.com", "03004444441", "Pass1234", "academy_admin")
    other_desk = create_user("Desk Two", "desk2@test.com", "03004444442", "Pass1234", "front_desk")
    connection = get_connection()
    try:
        other_academy = _insert_academy(connection, other_admin, "Other Academy")
        connection.execute(
            "INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)",
            (other_academy, other_desk),
        )
        _, other_batch = _insert_course_and_batch(
            connection, other_academy, teacher_id, "Physics", "Evening B",
            days="Tue,Thu", start_time="17:00", end_time="18:30",
        )
        connection.commit()
    finally:
        connection.close()
    return {"academy_id": other_academy, "desk_id": other_desk, "batch_id": other_batch}


def _execute(sql, params=()):
    """Run one SQL write statement and commit it."""
    connection = get_connection()
    try:
        connection.execute(sql, params)
        connection.commit()
    finally:
        connection.close()


def _user_count():
    """Return total rows in users table."""
    connection = get_connection()
    try:
        return connection.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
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


def test_enrollment_lists_dedupe_payment_status_and_order():
    """List helpers collapse multiple payment attempts and hide cancelled rows."""
    w = _make_world()
    assert list_student_enrollments(None) == []
    assert list_batch_students(None) == []

    eid = create_enrollment(w["student_id"], w["batch_id"])
    assert list_student_enrollments(w["student_id"])[0]["payment_status"] == "none"

    save_payment_attempt(eid, 5000, "easypaisa", "declined", "D-1")
    assert list_student_enrollments(w["student_id"])[0]["payment_status"] == "declined"

    save_payment_attempt(eid, 5000, "bank", "unconfirmed", "U-1")
    assert list_student_enrollments(w["student_id"])[0]["payment_status"] == "unconfirmed"

    record_payment(eid, 5000, "cash", staff_id=w["desk_id"])
    mine = list_student_enrollments(w["student_id"])
    assert len(mine) == 1
    assert mine[0]["status"] == "active"
    assert mine[0]["payment_status"] == "paid"

    cancelled_student = create_user("Cancelled", "c@test.com", "03003333334", "Pass1234", "student")
    pending_student = create_user("Pending", "p@test.com", "03003333335", "Pass1234", "student")
    cancelled_eid = create_enrollment(cancelled_student, w["batch_id"])
    create_enrollment(pending_student, w["batch_id"])
    _execute("UPDATE enrollments SET status = 'cancelled' WHERE id = ?", (cancelled_eid,))

    roster = list_batch_students(w["batch_id"])
    assert len(roster) == 2
    assert roster[0]["status"] == "active"
    assert roster[0]["name"] == "Student One"
    assert roster[1]["status"] == "pending"
    assert roster[1]["name"] == "Pending"


def test_payment_read_helpers_and_batch_checks(monkeypatch):
    """Read helpers enforce hold expiry, academy scope, and open-batch rules."""
    w = _make_world()
    other = _add_other_academy(w["teacher_id"])

    fresh_eid = create_enrollment(w["student_id"], w["batch_id"])
    s2 = create_user("Expired Plain", "e1@test.com", "03003333334", "Pass1234", "student")
    s3 = create_user("Expired Unconf", "e2@test.com", "03003333335", "Pass1234", "student")
    exp_plain = create_enrollment(s2, w["batch_id"])
    exp_unconf = create_enrollment(s3, w["batch_id"])
    save_payment_attempt(exp_unconf, 5000, "bank", "unconfirmed", "BK-1")
    _execute(
        "UPDATE enrollments SET created_at = ? WHERE id IN (?, ?)",
        (_hours_ago(25), exp_plain, exp_unconf),
    )
    other_eid = create_enrollment(w["student_id"], other["batch_id"])

    pending = list_pending_academy_enrollments(w["academy_id"])
    pending_ids = {row["enrollment_id"] for row in pending}
    assert fresh_eid in pending_ids
    assert exp_unconf in pending_ids
    assert exp_plain not in pending_ids
    assert other_eid not in pending_ids

    assert get_enrollment_fee_for_academy(fresh_eid, w["academy_id"]) == 5000
    with pytest.raises(NotAllowedError):
        get_enrollment_fee_for_academy(other_eid, w["academy_id"])
    with pytest.raises(NotFoundError):
        get_enrollment_fee_for_academy(99999, w["academy_id"])

    assert len(list_open_academy_batches(w["academy_id"])) == 1
    assert get_open_academy_batch(w["batch_id"], w["academy_id"])["fee"] == 5000
    with pytest.raises(NotAllowedError):
        get_open_academy_batch(other["batch_id"], w["academy_id"])

    monkeypatch.setattr(payments_service, "seats_left", lambda conn, bid: 0)
    with pytest.raises(ValidationError, match="no free seats"):
        get_open_academy_batch(w["batch_id"], w["academy_id"])


def test_my_courses_route_auth_and_receipt_links():
    """Student /my-courses shows empty state, pending ID, and receipt links after payment."""
    w = _make_world()
    other_student = create_user("Student Two", "s2@test.com", "03003333339", "Pass1234", "student")
    client = _build_client()

    guest = client.get("/my-courses", follow_redirects=False)
    assert guest.status_code == 303
    assert guest.headers["location"] == "/login"

    client.get(f"/_test/login/{w['teacher_id']}")
    assert client.get("/my-courses").status_code == 403

    client.get(f"/_test/login/{w['student_id']}")
    assert "You have not enrolled in any batches yet." in client.get("/my-courses").text

    eid = create_enrollment(w["student_id"], w["batch_id"])
    pending_html = client.get("/my-courses").text
    assert f"Pay cash at desk with ID #{eid}" in pending_html

    receipt_id = record_payment(eid, 5000, "cash", staff_id=w["desk_id"])
    assert get_student_receipt_map(w["student_id"])[eid]["id"] == receipt_id
    paid_html = client.get("/my-courses").text
    assert f"/receipts/{receipt_id}" in paid_html
    assert f"/receipts/{receipt_id}/pdf" in paid_html

    client.get(f"/_test/login/{other_student}")
    assert "Programming Fundamentals" not in client.get("/my-courses").text


def test_frontdesk_cash_routes_and_cross_academy_block():
    """Front desk cash page records own-academy cash and blocks other academies."""
    w = _make_world()
    other = _add_other_academy(w["teacher_id"])
    eid = create_enrollment(w["student_id"], w["batch_id"])
    other_eid = create_enrollment(w["student_id"], other["batch_id"])
    client = _build_client()

    assert client.get("/frontdesk/cash", follow_redirects=False).status_code == 303
    client.get(f"/_test/login/{w['student_id']}")
    assert client.get("/frontdesk/cash").status_code == 403

    client.get(f"/_test/login/{w['desk_id']}")
    page = client.get("/frontdesk/cash")
    assert page.status_code == 200
    assert "Programming Fundamentals" in page.text
    assert "Physics" not in page.text

    bad = client.post("/frontdesk/cash", data={"enrollment_id": "abc"})
    assert bad.status_code == 400
    assert "Enter a valid enrollment ID." in bad.text

    cross = client.post("/frontdesk/cash", data={"enrollment_id": str(other_eid)})
    assert cross.status_code == 403

    ok = client.post(
        "/frontdesk/cash",
        data={"enrollment_id": str(eid), "reference": "slip-1"},
        follow_redirects=False,
    )
    assert ok.status_code == 303
    assert ok.headers["location"].startswith("/receipts/")
    receipt_html = client.get(ok.headers["location"]).text
    assert "Student One" in receipt_html
    assert "slip-1" in receipt_html

    client.get(f"/_test/login/{w['admin_id']}")
    assert client.get("/frontdesk/cash").status_code == 200


def test_frontdesk_walkin_routes_paid_pending_and_validation():
    """Walk-in creates paid or pending students and never leaks or creates on bad batch."""
    w = _make_world()
    other = _add_other_academy(w["teacher_id"])
    level_val = next(iter(LEVELS), "")
    client = _build_client()

    assert client.get("/frontdesk/walkin", follow_redirects=False).status_code == 303
    client.get(f"/_test/login/{w['student_id']}")
    assert client.get("/frontdesk/walkin").status_code == 403

    client.get(f"/_test/login/{w['desk_id']}")
    form_page = client.get("/frontdesk/walkin")
    assert form_page.status_code == 200
    assert "Programming Fundamentals" in form_page.text
    assert "Physics" not in form_page.text

    paid = client.post(
        "/frontdesk/walkin",
        data={
            "name": "Walk In Paid",
            "mobile": "03005556666",
            "level": level_val,
            "batch_id": str(w["batch_id"]),
            "collect_cash": "1",
            "reference": "wi-1",
        },
        follow_redirects=False,
    )
    assert paid.status_code == 303
    assert paid.headers["location"].startswith("/receipts/")
    assert "Walk In Paid" in client.get(paid.headers["location"]).text

    missing_level = client.post(
        "/frontdesk/walkin",
        data={
            "name": "Missing Level",
            "mobile": "03005556667",
            "level": "",
            "batch_id": str(w["batch_id"]),
        },
    )
    assert missing_level.status_code == 400
    assert "class level" in missing_level.text.lower()

    pending = client.post(
        "/frontdesk/walkin",
        data={
            "name": "Walk In Pending",
            "mobile": "03005556667",
            "level": level_val,
            "batch_id": str(w["batch_id"]),
        },
        follow_redirects=False,
    )
    assert pending.status_code == 303
    assert pending.headers["location"].startswith("/frontdesk/cash?held=")
    assert "Walk-in seat held as Enrollment #" in client.get(pending.headers["location"]).text

    bad_name = client.post(
        "/frontdesk/walkin",
        data={"name": "", "mobile": "03005556668", "level": level_val, "batch_id": str(w["batch_id"])},
    )
    assert bad_name.status_code == 400

    before = _user_count()
    cross = client.post(
        "/frontdesk/walkin",
        data={
            "name": "Blocked User",
            "mobile": "03005556669",
            "level": level_val,
            "batch_id": str(other["batch_id"]),
        },
    )
    assert cross.status_code == 403
    assert _user_count() == before


def test_walkin_mobile_lookup_reuses_student_or_confirms_sibling():
    """Front desk sees existing matches by mobile and confirms reuse or a sibling."""
    w = _make_world()
    level_val = next(iter(LEVELS), "9th")
    client = _build_client()
    client.get(f"/_test/login/{w['desk_id']}")

    found = client.get("/frontdesk/walkin", params={"mobile": "+923003333333"})
    assert found.status_code == 200
    assert "Student One" in found.text

    prompt = client.post(
        "/frontdesk/walkin",
        data={
            "name": "Sibling One",
            "mobile": "03003333333",
            "level": level_val,
            "batch_id": str(w["batch_id"]),
        },
    )
    assert prompt.status_code == 200
    assert "Confirm the right name" in prompt.text
    assert "Student One" in prompt.text

    before_users = _user_count()
    reused = client.post(
        "/frontdesk/walkin",
        data={
            "mobile": "03003333333",
            "batch_id": str(w["batch_id"]),
            "student_id": str(w["student_id"]),
            "collect_cash": "1",
        },
        follow_redirects=False,
    )
    assert reused.status_code == 303
    assert reused.headers["location"].startswith("/receipts/")
    assert _user_count() == before_users

    sibling = client.post(
        "/frontdesk/walkin",
        data={
            "name": "Sibling One",
            "mobile": "03003333333",
            "level": level_val,
            "batch_id": str(w["batch_id"]),
            "student_id": "new",
            "confirm_new": "1",
        },
        follow_redirects=False,
    )
    assert sibling.status_code == 303
    assert sibling.headers["location"].startswith("/frontdesk/cash?held=")
    assert _user_count() == before_users + 1