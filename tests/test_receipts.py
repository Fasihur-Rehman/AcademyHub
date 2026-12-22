"""Tests for receipts, QR PNGs, PDF downloads, and gate verification."""

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.database import get_connection, init_db
from app.errors import NotAllowedError, NotFoundError, ValidationError
from app.main import create_app
from app.services.accounts import create_user
from app.services.enrollment import create_enrollment
from app.services.payments import record_payment
from app.services.receipts import (
    get_receipt_details,
    list_academy_receipts,
    list_student_receipts,
    make_qr_png,
    make_receipt_pdf,
    verify_token,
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
    """Start each test with an empty schema in the temporary test database."""
    init_db()
    connection = get_connection()
    try:
        for table in CLEAR_ORDER:
            connection.execute(f"DELETE FROM {table}")
        connection.commit()
    finally:
        connection.close()


def _insert_academy(connection, admin_id, name):
    """Insert an approved academy and return its id."""
    return connection.execute(
        """
        INSERT INTO academies
            (admin_id, name, area, city, address, contact, email,
             programs, description, working_hours, status)
        VALUES (?, ?, 'Hayatabad', 'Peshawar', 'Phase 3', '0915551234',
                'info@city.pk', 'Computer Science', 'Coaching center',
                '09:00-20:00', 'approved')
        """,
        (admin_id, name),
    ).lastrowid


def _make_world():
    """Insert two academies, staff, students, and one paid receipt in academy one."""
    admin_id = create_user("Admin One", "admin@test.com", "03001111111", "Pass1234", "academy_admin")
    desk_id = create_user("Desk One", "desk@test.com", "03001111112", "Pass1234", "front_desk")
    teacher_id = create_user("Teacher One", "teach@test.com", "03002222222", "Pass1234", "teacher")
    student_id = create_user("Student One", "stud@test.com", "03003333333", "Pass1234", "student")
    other_student = create_user("Student Two", "stud2@test.com", "03003333334", "Pass1234", "student")
    other_admin = create_user("Admin Two", "admin2@test.com", "03004444441", "Pass1234", "academy_admin")
    other_desk = create_user("Desk Two", "desk2@test.com", "03004444442", "Pass1234", "front_desk")

    connection = get_connection()
    try:
        academy_id = _insert_academy(connection, admin_id, "City Academy")
        other_academy = _insert_academy(connection, other_admin, "Other Academy")
        connection.execute(
            "INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)",
            (academy_id, desk_id),
        )
        connection.execute(
            "INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)",
            (other_academy, other_desk),
        )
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

    enrollment_id = create_enrollment(student_id, batch_id)
    receipt_id = record_payment(enrollment_id, 5000, "cash", staff_id=desk_id, reference="desk-1")
    receipt = get_receipt_details(receipt_id, student_id, "student")
    return {
        "admin_id": admin_id,
        "desk_id": desk_id,
        "teacher_id": teacher_id,
        "student_id": student_id,
        "other_student": other_student,
        "other_desk": other_desk,
        "academy_id": academy_id,
        "other_academy": other_academy,
        "enrollment_id": enrollment_id,
        "receipt_id": receipt_id,
        "receipt": receipt,
    }


def _execute(sql, params=()):
    """Run one SQL write statement and commit it."""
    connection = get_connection()
    try:
        connection.execute(sql, params)
        connection.commit()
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


def test_receipt_queries_and_access_checks():
    """List and detail lookups enforce student ownership and academy boundaries."""
    w = _make_world()
    assert len(list_student_receipts(w["student_id"])) == 1
    assert list_student_receipts(w["other_student"]) == []
    assert len(list_academy_receipts(w["academy_id"])) == 1
    assert list_academy_receipts(w["other_academy"]) == []

    staff_view = get_receipt_details(w["receipt_id"], w["desk_id"], "front_desk", w["academy_id"])
    assert staff_view["number"] == w["receipt"]["number"]

    with pytest.raises(ValidationError):
        get_receipt_details(0, w["student_id"], "student")
    with pytest.raises(NotFoundError):
        get_receipt_details(99999, w["student_id"], "student")
    with pytest.raises(NotAllowedError):
        get_receipt_details(w["receipt_id"], w["other_student"], "student")
    with pytest.raises(NotAllowedError):
        get_receipt_details(w["receipt_id"], w["other_desk"], "front_desk", w["other_academy"])
    with pytest.raises(NotAllowedError):
        get_receipt_details(w["receipt_id"], w["teacher_id"], "teacher")


def test_qr_png_and_pdf_generation_handle_non_latin_text():
    """QR returns PNG bytes and PDF handles non-Latin-1 characters without crashing."""
    w = _make_world()
    png = make_qr_png(w["receipt"]["token"])
    assert png.startswith(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(ValidationError):
        make_qr_png("   ")

    custom = dict(w["receipt"])
    custom["student_name"] = "Ali \u2014 \u062e\u0627\u0646"
    pdf = make_receipt_pdf(custom)
    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 500


def test_verify_token_checks_match_academy_and_statuses():
    """Token verification rejects blank, wrong, cross-academy, inactive, or unpaid rows."""
    w = _make_world()
    token = w["receipt"]["token"]

    blank = verify_token("   ")
    assert blank["valid"] is False
    assert blank["result"] == "Invalid"
    wrong = verify_token("wrong-token")
    assert wrong["result"] == "Invalid"
    assert "no receipt matched" in wrong["reason"].lower()

    cross = verify_token(token, academy_id=w["other_academy"])
    assert cross["valid"] is False
    assert cross["result"] == "Other Academy"
    assert cross["receipt"] is None
    assert "different academy" in cross["reason"]

    ok = verify_token(token, academy_id=w["academy_id"])
    assert ok["valid"] is True
    assert ok["result"] == "Valid"
    assert ok["receipt"]["number"] == w["receipt"]["number"]

    _execute("UPDATE enrollments SET status = 'cancelled' WHERE id = ?", (w["enrollment_id"],))
    cancelled = verify_token(token, academy_id=w["academy_id"])
    assert cancelled["valid"] is False
    assert cancelled["result"] == "Cancelled"
    assert "no longer active" in cancelled["reason"]

    _execute("UPDATE enrollments SET status = 'active' WHERE id = ?", (w["enrollment_id"],))
    _execute("UPDATE payments SET status = 'declined' WHERE id = ?", (w["receipt"]["payment_id"],))
    unpaid = verify_token(token, academy_id=w["academy_id"])
    assert unpaid["valid"] is False
    assert unpaid["result"] == "Payment Pending"
    assert "not marked as paid" in unpaid["reason"]


def test_receipt_list_detail_qr_and_pdf_routes():
    """Receipt endpoints serve HTML, QR PNG, and PDF while blocking unauthorized users."""
    w = _make_world()
    rid = w["receipt_id"]
    number = w["receipt"]["number"]
    client = _build_client()

    guest = client.get("/receipts", follow_redirects=False)
    assert guest.status_code == 303
    assert guest.headers["location"] == "/login"

    client.get(f"/_test/login/{w['teacher_id']}")
    assert client.get("/receipts").status_code == 403
    assert client.get(f"/receipts/{rid}").status_code == 403

    client.get(f"/_test/login/{w['student_id']}")
    assert number in client.get("/receipts").text
    detail = client.get(f"/receipts/{rid}")
    assert detail.status_code == 200
    assert number in detail.text
    assert f"/receipts/{rid}/qr" in detail.text
    assert f"/receipts/{rid}/pdf" in detail.text

    qr_resp = client.get(f"/receipts/{rid}/qr")
    assert qr_resp.status_code == 200
    assert qr_resp.headers["content-type"] == "image/png"
    assert qr_resp.headers["cache-control"] == "no-store"
    assert qr_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

    pdf_resp = client.get(f"/receipts/{rid}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.headers["cache-control"] == "no-store"
    assert f"{number}.pdf" in pdf_resp.headers["content-disposition"]
    assert pdf_resp.content.startswith(b"%PDF-")

    assert client.get("/receipts/99999").status_code == 404

    client.get(f"/_test/login/{w['other_student']}")
    assert "No receipts are available yet." in client.get("/receipts").text
    assert client.get(f"/receipts/{rid}").status_code == 403
    assert client.get(f"/receipts/{rid}/qr").status_code == 403
    assert client.get(f"/receipts/{rid}/pdf").status_code == 403

    client.get(f"/_test/login/{w['desk_id']}")
    assert number in client.get("/receipts").text
    assert client.get(f"/receipts/{rid}").status_code == 200

    client.get(f"/_test/login/{w['other_desk']}")
    assert client.get(f"/receipts/{rid}").status_code == 403
    assert client.get(f"/receipts/{rid}/qr").status_code == 403
    assert client.get(f"/receipts/{rid}/pdf").status_code == 403


def test_frontdesk_verify_routes_and_scanner_asset():
    """Verification page restricts roles, serves local QR JS, and hides other academies."""
    w = _make_world()
    token = w["receipt"]["token"]
    client = _build_client()

    guest = client.get("/frontdesk/verify", follow_redirects=False)
    assert guest.status_code == 303
    assert guest.headers["location"] == "/login"

    client.get(f"/_test/login/{w['student_id']}")
    assert client.get("/frontdesk/verify").status_code == 403

    client.get(f"/_test/login/{w['teacher_id']}")
    assert client.get("/frontdesk/verify").status_code == 403

    client.get(f"/_test/login/{w['desk_id']}")
    page = client.get("/frontdesk/verify")
    assert page.status_code == 200
    assert "/static/html5-qrcode.min.js" in page.text
    assert client.get("/static/html5-qrcode.min.js").status_code == 200

    blank = client.post("/frontdesk/verify", data={"token": "   "})
    assert blank.status_code == 200
    assert "Enter or scan a receipt token." in blank.text

    wrong = client.post("/frontdesk/verify", data={"token": "  missing-tok  "})
    assert wrong.status_code == 200
    assert "No receipt matched" in wrong.text
    assert 'value="missing-tok"' in wrong.text

    valid = client.post("/frontdesk/verify", data={"token": token})
    assert valid.status_code == 200
    assert "Valid receipt - allow student entry." in valid.text
    assert "Student One" in valid.text
    assert w["receipt"]["number"] in valid.text

    client.get(f"/_test/login/{w['other_desk']}")
    cross = client.post("/frontdesk/verify", data={"token": token})
    assert cross.status_code == 200
    assert "different academy" in cross.text
    assert "Student One" not in cross.text

    client.get(f"/_test/login/{w['admin_id']}")
    admin_ok = client.post("/frontdesk/verify", data={"token": token})
    assert admin_ok.status_code == 200
    assert "Valid receipt - allow student entry." in admin_ok.text


def test_api_verify_is_frontdesk_only_and_hides_other_academies():
    """GET /api/verify/{token} restricts access to front desk, uses no-store, and returns result statuses."""
    w = _make_world()
    token = w["receipt"]["token"]
    client = _build_client()

    guest = client.get(f"/api/verify/{token}", follow_redirects=False)
    assert guest.status_code == 303
    assert guest.headers["location"] == "/login"

    client.get(f"/_test/login/{w['student_id']}")
    assert client.get(f"/api/verify/{token}").status_code == 403

    client.get(f"/_test/login/{w['admin_id']}")
    assert client.get(f"/api/verify/{token}").status_code == 403

    client.get(f"/_test/login/{w['desk_id']}")
    ok = client.get(f"/api/verify/{token}")
    assert ok.status_code == 200
    assert ok.headers["cache-control"] == "no-store"
    data = ok.json()
    assert data["result"] == "Valid"
    assert data["valid"] is True
    assert data["receipt"]["number"] == w["receipt"]["number"]
    assert data["receipt"]["student_name"] == "Student One"
    assert "token" not in data["receipt"]

    missing_resp = client.get("/api/verify/no-such-token")
    assert missing_resp.headers["cache-control"] == "no-store"
    missing = missing_resp.json()
    assert missing["result"] == "Invalid"
    assert missing["receipt"] is None

    client.get(f"/_test/login/{w['other_desk']}")
    other = client.get(f"/api/verify/{token}").json()
    assert other["result"] == "Other Academy"
    assert other["valid"] is False
    assert other["receipt"] is None
    assert "Student One" not in str(other)
