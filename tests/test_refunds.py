"""Tests for /academy/enrollments (UC-19), student cancellation (UC-13), and refunds (UC-20)."""

import asyncio

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.errors import NotAllowedError, NotFoundError, ValidationError
from app.main import create_app
from app.services.accounts import create_user
from app.services.enrollment import create_enrollment, list_academy_enrollments
from app.services.payments import record_payment
from app.services.refunds import (
    academy_cancel_enrollment,
    cancel_enrollment,
    decide_refund,
    list_academy_refunds,
)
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
    """Start each test with an empty schema in the temporary database."""
    init_db()
    connection = get_connection()
    try:
        for table in CLEAR_ORDER:
            connection.execute(f"DELETE FROM {table}")
        connection.commit()
    finally:
        connection.close()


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


def _make_world():
    """Create two approved academies, staff, students, courses, and batches."""
    admin_id = create_user("Admin One", "admin@r.test", "03001111111", "Pass1234", "academy_admin")
    desk_id = create_user("Desk One", "desk@r.test", "03001111112", "Pass1234", "front_desk")
    teacher_id = create_user("Teacher One", "teach@r.test", "03002222222", "Pass1234", "teacher")
    student_id = create_user("Ali Khan", "ali@r.test", "03003333333", "Pass1234", "student")
    other_student = create_user("Sara Bibi", "sara@r.test", "03003333334", "Pass1234", "student")
    other_admin = create_user("Admin Two", "admin2@r.test", "03004444441", "Pass1234", "academy_admin")
    connection = get_connection()
    try:
        academy_id = _insert_academy(connection, admin_id, "City Academy")
        other_academy = _insert_academy(connection, other_admin, "Other Academy")
        connection.execute(
            "INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)",
            (academy_id, desk_id),
        )
        course_id = connection.execute(
            """
            INSERT INTO courses
                (academy_id, name, description, program, level, fee, duration_weeks, available)
            VALUES (?, 'Python Basics', 'Intro course', 'Computer Science',
                    '1st Year', 5000, 12, 1)
            """,
            (academy_id,),
        ).lastrowid
        batch_id = connection.execute(
            """
            INSERT INTO batches
                (course_id, teacher_id, name, days, start_time, end_time,
                 start_date, end_date, capacity, closed)
            VALUES (?, ?, 'Morning A', 'Mon,Wed,Fri', '15:00', '16:30',
                    '2026-01-05', '2026-03-30', 30, 0)
            """,
            (course_id, teacher_id),
        ).lastrowid
        other_course = connection.execute(
            """
            INSERT INTO courses
                (academy_id, name, description, program, level, fee, duration_weeks, available)
            VALUES (?, 'Chemistry', 'Science course', 'Pre-Medical',
                    '1st Year', 6000, 12, 1)
            """,
            (other_academy,),
        ).lastrowid
        other_batch = connection.execute(
            """
            INSERT INTO batches
                (course_id, teacher_id, name, days, start_time, end_time,
                 start_date, end_date, capacity, closed)
            VALUES (?, ?, 'Evening B', 'Tue,Thu', '17:00', '18:30',
                    '2026-01-05', '2026-03-30', 25, 0)
            """,
            (other_course, teacher_id),
        ).lastrowid
        connection.commit()
    finally:
        connection.close()
    return {
        "admin_id": admin_id,
        "desk_id": desk_id,
        "teacher_id": teacher_id,
        "student_id": student_id,
        "other_student": other_student,
        "other_admin": other_admin,
        "academy_id": academy_id,
        "other_academy": other_academy,
        "course_id": course_id,
        "batch_id": batch_id,
        "other_batch": other_batch,
    }


def _fetch_one(sql, params=()):
    """Fetch one row from the temporary database."""
    connection = get_connection()
    try:
        return connection.execute(sql, params).fetchone()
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


def test_student_cancel_unpaid_and_paid_enrollment():
    """Unpaid cancel releases seat; paid cancel requires a reason and creates one refund."""
    w = _make_world()
    eid = create_enrollment(w["student_id"], w["batch_id"])
    with pytest.raises(NotAllowedError):
        cancel_enrollment(w["other_student"], eid, "Not mine")
    result = cancel_enrollment(w["student_id"], eid)
    assert result["refund_id"] is None
    assert _fetch_one("SELECT status FROM enrollments WHERE id = ?", (eid,))["status"] == "cancelled"

    paid_eid = create_enrollment(w["other_student"], w["batch_id"])
    record_payment(paid_eid, 5000, "cash", staff_id=w["desk_id"])
    with pytest.raises(ValidationError, match="reason"):
        cancel_enrollment(w["other_student"], paid_eid, "  ")
    with pytest.raises(ValidationError, match="500"):
        cancel_enrollment(w["other_student"], paid_eid, "x" * 501)

    done = cancel_enrollment(w["other_student"], paid_eid, "Moving out of Peshawar.")
    assert done["refund_id"] is not None
    refund = _fetch_one("SELECT status, reason FROM refunds WHERE id = ?", (done["refund_id"],))
    assert refund["status"] == "pending"
    assert refund["reason"] == "Moving out of Peshawar."


def test_academy_enrollments_search_filter_and_cancel_routes():
    """Academy admin can filter own enrollments, view detail, cancel, and cannot see other academies."""
    w = _make_world()
    eid = create_enrollment(w["student_id"], w["batch_id"])
    record_payment(eid, 5000, "cash", staff_id=w["desk_id"])
    other_eid = create_enrollment(w["student_id"], w["other_batch"])

    assert len(list_academy_enrollments(w["academy_id"], search="03003333333")) == 1
    assert len(list_academy_enrollments(w["academy_id"], search="Ali")) == 1
    assert list_academy_enrollments(w["academy_id"], status="pending") == []
    assert len(list_academy_enrollments(w["academy_id"], course_id=w["course_id"], status="active")) == 1

    client = _build_client()
    assert client.get("/academy/enrollments", follow_redirects=False).status_code == 303
    client.get(f"/_test/login/{w['student_id']}")
    assert client.get("/academy/enrollments").status_code == 403

    client.get(f"/_test/login/{w['admin_id']}")
    page = client.get("/academy/enrollments?q=Ali&status=active")
    assert page.status_code == 200
    assert "Ali Khan" in page.text
    assert "Chemistry" not in page.text

    assert client.get(f"/academy/enrollments/{other_eid}").status_code == 403

    bad = client.post(f"/academy/enrollments/{eid}/cancel", data={"reason": "  "})
    assert bad.status_code == 400

    ok = client.post(
        f"/academy/enrollments/{eid}/cancel",
        data={"reason": "Batch rescheduled"},
        follow_redirects=False,
    )
    assert ok.status_code == 303
    detail = client.get(f"/academy/enrollments/{eid}")
    assert "Batch rescheduled" in detail.text
    assert "pending" in detail.text


def test_student_cancel_routes_confirm_and_redirect():
    """Student can open the cancel confirmation page and cancel with redirect to /my-courses."""
    w = _make_world()
    eid = create_enrollment(w["student_id"], w["batch_id"])
    client = _build_client()

    client.get(f"/_test/login/{w['student_id']}")
    confirm = client.get(f"/enrollments/{eid}/cancel")
    assert confirm.status_code == 200
    assert "Python Basics" in confirm.text

    resp = client.post(f"/enrollments/{eid}/cancel", data={"reason": ""}, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/my-courses"
    assert "Enrollment cancelled" in client.get("/my-courses").text


def test_decide_refund_cash_reject_and_online_gateway(monkeypatch):
    """Cash approves directly, rejection needs a reason, and online calls the gateway with retry."""
    w = _make_world()
    cash_eid = create_enrollment(w["student_id"], w["batch_id"])
    record_payment(cash_eid, 5000, "cash", staff_id=w["desk_id"])
    cash_refund = academy_cancel_enrollment(
        w["academy_id"], w["admin_id"], cash_eid, "Student withdrew"
    )["refund_id"]

    with pytest.raises(NotAllowedError):
        asyncio.run(decide_refund(cash_refund, w["other_academy"], True, actor_id=w["other_admin"]))
    with pytest.raises(NotFoundError):
        asyncio.run(decide_refund(99999, w["academy_id"], True, actor_id=w["admin_id"]))
    with pytest.raises(ValidationError, match="reason"):
        asyncio.run(decide_refund(cash_refund, w["academy_id"], False, "", actor_id=w["admin_id"]))

    res_cash = asyncio.run(
        decide_refund(cash_refund, w["academy_id"], True, "Handed over at desk", actor_id=w["admin_id"])
    )
    assert res_cash["status"] == "refunded"

    online_eid = create_enrollment(w["other_student"], w["batch_id"])
    record_payment(online_eid, 5000, "jazzcash", reference="JC-REF-1")
    online_refund = cancel_enrollment(w["other_student"], online_eid, "Timing changed")["refund_id"]

    async def down(amount, method, reference, outcome="refunded"):
        raise ConnectionError("Gateway down")

    monkeypatch.setattr("app.services.refunds.send_refund_to_gateway", down)
    pending_res = asyncio.run(
        decide_refund(online_refund, w["academy_id"], True, "Approved", actor_id=w["admin_id"])
    )
    assert pending_res["status"] == "approved_pending"

    async def failed(amount, method, reference, outcome="refunded"):
        return "failed"

    monkeypatch.setattr("app.services.refunds.send_refund_to_gateway", failed)
    fail_res = asyncio.run(
        decide_refund(online_refund, w["academy_id"], True, "Retry 1", actor_id=w["admin_id"])
    )
    assert fail_res["status"] == "failed"

    async def ok(amount, method, reference, outcome="refunded"):
        return "refunded"

    monkeypatch.setattr("app.services.refunds.send_refund_to_gateway", ok)
    ok_res = asyncio.run(
        decide_refund(online_refund, w["academy_id"], True, "Retry 2", actor_id=w["admin_id"])
    )
    assert ok_res["status"] == "refunded"
    assert len(list_academy_refunds(w["academy_id"])) == 2

    client = _build_client()
    client.get(f"/_test/login/{w['admin_id']}")
    page = client.get("/academy/refunds")
    assert page.status_code == 200
    assert "Ali Khan" in page.text
    assert "Sara Bibi" in page.text
