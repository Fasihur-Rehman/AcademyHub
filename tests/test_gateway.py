"""Tests for the mock payment gateway."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.errors import NotFoundError, ValidationError
from app.jobs import run_jobs
from app.main import app
from app.services.accounts import create_user
from app.services.gateway import (
    mock_pay_result,
    mock_refund_result,
    pending_payment,
    send_refund_to_gateway,
    send_to_gateway,
    take_online_payment,
)
from app.services.enrollment import create_enrollment
from app.services.notifications import notify, send_pending_notifications


@pytest.fixture
def database(tmp_path, monkeypatch):
    """Create a fresh database file for one test."""
    db_file = tmp_path / "gateway.db"
    monkeypatch.setenv("ACADEMYHUB_DB", str(db_file))
    init_db()
    return str(db_file)


def test_mock_pay_can_answer_paid_or_declined():
    """The tester chooses the mock result."""
    paid = mock_pay_result(5000, "jazzcash", "pay-1", "paid")
    declined = mock_pay_result(5000, "easypaisa", "pay-2", "declined")
    assert paid == {"status": "paid"}
    assert declined == {"status": "declined"}


def test_mock_refund_can_answer_failed():
    """A refund mock can fail on purpose."""
    result = mock_refund_result(5000, "bank", "pay-1", "failed")
    assert result == {"status": "failed"}


def test_mock_gateway_routes(database):
    """The mock API is a real POST endpoint on this site."""
    client = TestClient(app)
    paid = client.post(
        "/mock-gateway/pay",
        json={"amount": 5000, "method": "jazzcash", "reference": "r1", "outcome": "paid"},
    )
    refunded = client.post(
        "/mock-gateway/refund",
        json={"amount": 5000, "method": "jazzcash", "reference": "r1", "outcome": "refunded"},
    )
    assert paid.json() == {"status": "paid"}
    assert refunded.json() == {"status": "refunded"}


def test_send_to_gateway_uses_the_mock(database, monkeypatch):
    """The shared function posts to the mock and returns its status."""

    def fake_post(path, payload):
        assert path == "/mock-gateway/pay"
        return {"status": payload["outcome"]}

    monkeypatch.setattr("app.services.gateway._post", fake_post)
    status = asyncio.run(send_to_gateway(5000, "jazzcash", "pay-1", "declined"))
    assert status == "declined"


def test_slow_gateway_becomes_unconfirmed(database, monkeypatch):
    """A mock that takes too long is stored as unconfirmed, not as a crash."""
    monkeypatch.setattr("app.services.gateway.TIMEOUT_SECONDS", 0.05)

    def slow_post(path, payload):
        time.sleep(0.2)
        return {"status": "paid"}

    monkeypatch.setattr("app.services.gateway._post", slow_post)
    status = asyncio.run(send_to_gateway(5000, "jazzcash", "pay-1", "slow"))
    assert status == "unconfirmed"


def test_unreachable_gateway_raises_connection_error(database, monkeypatch):
    """A down server is reported as ConnectionError."""

    def down_post(path, payload):
        raise ConnectionError("The payment gateway could not be reached. Try again in a few minutes.")

    monkeypatch.setattr("app.services.gateway._post", down_post)
    with pytest.raises(ConnectionError):
        asyncio.run(send_to_gateway(5000, "jazzcash", "pay-1"))
    monkeypatch.setattr("app.services.gateway._post", lambda path, payload: {"status": "refunded"})
    status = asyncio.run(send_refund_to_gateway(5000, "jazzcash", "pay-1"))
    assert status == "refunded"


def _seed_pending_enrollment(student_id):
    """Insert an approved academy, course, batch, and pending enrollment for tests."""
    admin_id = create_user("Admin One", "admin@gw.test", "03001110001", "Pass1234", "academy_admin")
    teacher_id = create_user("Teacher One", "teach@gw.test", "03001110002", "Pass1234", "teacher")
    connection = get_connection()
    try:
        academy_id = connection.execute(
            """
            INSERT INTO academies
                (admin_id, name, area, city, address, contact, email,
                 programs, description, working_hours, status)
            VALUES (?, 'City Academy', 'Hayatabad', 'Peshawar', 'Phase 3',
                    '0915551234', 'info@city.pk', 'Computer Science',
                    'Coaching center', '09:00-20:00', 'approved')
            """,
            (admin_id,),
        ).lastrowid
        course_id = connection.execute(
            """
            INSERT INTO courses
                (academy_id, name, description, program, level, fee, duration_weeks, available)
            VALUES (?, 'Programming Fundamentals', 'Intro course', 'Computer Science',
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
        connection.commit()
    finally:
        connection.close()
    return create_enrollment(student_id, batch_id)


def test_student_can_pay_a_pending_enrollment(database, monkeypatch):
    """A paid mock result is handed to record_payment and issues a receipt."""
    student_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    enrollment_id = _seed_pending_enrollment(student_id)
    monkeypatch.setattr("app.services.gateway._post", lambda path, payload: {"status": "paid"})
    result = asyncio.run(take_online_payment(student_id, enrollment_id, "jazzcash", "paid"))
    assert result["status"] == "paid"
    assert result["receipt_id"] == 1


def test_another_student_page_still_uses_the_shared_list(database):
    """The pay page reads enrollments through the shared list function."""
    student_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    enrollment_id = _seed_pending_enrollment(student_id)
    row = pending_payment(student_id, enrollment_id)
    assert row["fee"] == 5000
    with pytest.raises(NotFoundError):
        pending_payment(student_id, 99)


def test_wrong_method_is_refused(database):
    """Cash is not an online method."""
    student_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    enrollment_id = _seed_pending_enrollment(student_id)
    with pytest.raises(ValidationError):
        asyncio.run(take_online_payment(student_id, enrollment_id, "cash", "paid"))


def test_pay_page_is_for_students(database):
    """A teacher cannot open the student payment page."""
    create_user("Ayesha Khan", "ayesha@example.com", "03002220001", "academy1", "teacher")
    client = TestClient(app)
    client.post("/login", data={"email": "ayesha@example.com", "password": "academy1"})
    denied = client.get("/pay/1")
    assert denied.status_code == 403


def test_background_jobs_run_without_raising(database):
    """Hold expiry, payment retry, and notices can all run together."""
    asyncio.run(run_jobs())


def test_notice_fails_after_three_tries(database, monkeypatch):
    """Three failed sends mark the notice as failed."""
    def fail():
        raise RuntimeError("The notice could not be sent.")

    monkeypatch.setattr("app.services.notifications._simulate_send", fail)
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    notify(user_id, "Pay before the hold ends.")
    connection = get_connection()
    try:
        connection.execute(
            "UPDATE notifications SET created_at = '2020-01-01 00:00:00'"
        )
        connection.commit()
    finally:
        connection.close()
    send_pending_notifications()
    send_pending_notifications()
    send_pending_notifications()
    connection = get_connection()
    try:
        row = connection.execute("SELECT status, attempts FROM notifications").fetchone()
    finally:
        connection.close()
    assert row["status"] == "failed"
    assert row["attempts"] == 3


def test_pending_notice_is_marked_sent(database):
    """The sender simulates one successful delivery."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    notify(user_id, "Your seat is held.")
    send_pending_notifications()
    connection = get_connection()
    try:
        row = connection.execute("SELECT status, attempts FROM notifications").fetchone()
    finally:
        connection.close()
    assert row["status"] == "sent"
    assert row["attempts"] == 1
