"""Tests for academy profile editing and the enrollment and payment reports."""

import os

import pytest
from fastapi.testclient import TestClient

from app.errors import NotFoundError, ValidationError
from app.main import app
from app.services import profile
from app.services.accounts import create_user
from app.services.profile import check_logo, get_profile, update_academy_profile
from app.services.report_export import report_csv, report_pdf
from app.services.reports import enrollment_report, payment_report
from tests.catalog_helpers import (add_academy, add_batch, add_course, add_enrollment, add_teacher,
                                   database, run_sql, world)

__all__ = ["database"]

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
FORM = {"name": "New Name", "description": "Text", "address": "Road 2", "contact": "0300",
        "working_hours": "8-4", "programs": "Arts, Engineering"}


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(profile, "data_path", lambda name: str(tmp_path / name))
    return tmp_path


def test_profile_update_saves_fields(database):
    ids = world()
    update_academy_profile(ids["academy"], dict(FORM, user_id=ids["admin"]))
    saved = get_profile(ids["academy"])
    assert saved["name"] == "New Name" and saved["programs"] == "Arts, Engineering"


def test_profile_rejects_bad_text_and_programs(database):
    ids = world()
    with pytest.raises(ValidationError, match="academy name"):
        update_academy_profile(ids["academy"], dict(FORM, name=""))
    with pytest.raises(ValidationError, match="Choose programs"):
        update_academy_profile(ids["academy"], dict(FORM, programs="Cooking"))


def test_logo_is_checked_by_content_and_size(database):
    assert check_logo(PNG) == ".png"
    assert check_logo(b"\xff\xd8\xff\xe0data") == ".jpg"
    with pytest.raises(ValidationError, match="JPG or PNG"):
        check_logo(b"GIF89a....")
    with pytest.raises(ValidationError, match="2 MB"):
        check_logo(PNG + b"0" * (2 * 1024 * 1024))


def test_logo_saved_under_random_name(database, uploads):
    ids = world()
    update_academy_profile(ids["academy"], dict(FORM), PNG)
    path = get_profile(ids["academy"])["logo_path"]
    assert path.startswith("uploads/logos/") and path.endswith(".png")
    assert os.path.isfile(uploads / path)
    update_academy_profile(ids["academy"], dict(FORM), PNG)
    assert get_profile(ids["academy"])["logo_path"] != path


def test_profile_of_a_missing_academy_raises(database):
    with pytest.raises(NotFoundError):
        get_profile(999)


def _paid(batch_id, method, amount, when="2026-03-10 10:00:00", status="paid"):
    enrollment = add_enrollment(batch_id, "active")
    run_sql("INSERT INTO payments (enrollment_id, amount, method, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (enrollment, amount, method, status, when))
    return enrollment


def test_enrollment_report_counts_by_status_and_dates(database):
    ids = world(capacity=10)
    add_enrollment(ids["batch"], "pending")
    add_enrollment(ids["batch"], "active")
    add_enrollment(ids["batch"], "cancelled")
    run_sql("UPDATE enrollments SET created_at = '2026-05-05 09:00:00' WHERE id = 1")
    report = enrollment_report(ids["academy"], "2026-01-01", "2026-01-01")
    assert report["counts"] == {"pending": 0, "active": 1, "cancelled": 1} and report["total"] == 2
    assert enrollment_report(ids["academy"], "2026-05-05", "2026-05-05")["counts"]["pending"] == 1
    assert enrollment_report(ids["academy"], "2030-01-01", "2030-01-02")["total"] == 0


def test_payment_report_totals_and_net(database):
    ids = world(capacity=10)
    _paid(ids["batch"], "cash", 1000)
    _paid(ids["batch"], "jazzcash", 2000)
    _paid(ids["batch"], "bank", 500)
    _paid(ids["batch"], "cash", 9999, status="declined")
    refunded = _paid(ids["batch"], "easypaisa", 700)
    run_sql("INSERT INTO refunds (enrollment_id, reason, status, created_at) VALUES (?, 'x', 'refunded', '2026-03-11 10:00:00')", (refunded,))
    report = payment_report(ids["academy"], "2026-03-01", "2026-03-31")
    assert (report["cash_total"], report["online_total"], report["refund_total"], report["net"]) == (1000, 3200, 700, 3500)
    assert payment_report(ids["academy"], "2026-04-01", "2026-04-30")["total"] == 0


def test_report_filters_and_validation(database):
    ids = world(capacity=10)
    other_course = add_course(ids["academy"], "Maths")
    other_batch = add_batch(other_course, ids["teacher"], name="Maths batch", days="Fri")
    _paid(ids["batch"], "cash", 100)
    _paid(other_batch, "cash", 50)
    assert payment_report(ids["academy"], "2026-03-01", "2026-03-31", course_id=other_course)["cash_total"] == 50
    assert payment_report(ids["academy"], "2026-03-01", "2026-03-31", batch_id=ids["batch"])["cash_total"] == 100
    foreign_academy, _ = add_academy("Other Academy")
    foreign_course = add_course(foreign_academy, "Foreign")
    with pytest.raises(ValidationError, match="own academy"):
        payment_report(ids["academy"], "2026-03-01", "2026-03-31", course_id=foreign_course)
    with pytest.raises(ValidationError, match="own academy"):
        enrollment_report(ids["academy"], "2026-03-01", "2026-03-31", batch_id=999)
    with pytest.raises(ValidationError, match="YYYY-MM-DD"):
        enrollment_report(ids["academy"], "bad", "2026-03-31")
    with pytest.raises(ValidationError, match="before the start"):
        enrollment_report(ids["academy"], "2026-04-01", "2026-03-31")


def test_exports_make_csv_and_pdf_and_neutralise_formulas(database):
    ids = world(capacity=10)
    _paid(ids["batch"], "cash", 100)
    run_sql("UPDATE users SET name = '=HYPERLINK(1)' WHERE role = 'student'")
    report = payment_report(ids["academy"], "2026-03-01", "2026-03-31")
    text = report_csv("payment", report)
    assert text.splitlines()[0].startswith("Type,Student") and "'=HYPERLINK(1)" in text
    assert report_pdf("payment", report, "Payment report").startswith(b"%PDF")
    assert report_pdf("enrollment", enrollment_report(ids["academy"], "2026-01-01", "2026-12-31"), "Enrollments").startswith(b"%PDF")


@pytest.fixture
def admin_client(database):
    ids = world(capacity=10)
    create_user("Boss", "boss@x.test", "03001234567", "academy1", "academy_admin")
    run_sql("UPDATE academies SET admin_id = (SELECT id FROM users WHERE email = 'boss@x.test') WHERE id = ?", (ids["academy"],))
    client = TestClient(app)
    client.post("/login", data={"email": "boss@x.test", "password": "academy1"}, follow_redirects=False)
    return client, ids


def test_report_page_shows_results_and_downloads(admin_client):
    client, ids = admin_client
    _paid(ids["batch"], "cash", 100)
    page = client.get("/academy/reports?kind=payment&start=2026-03-01&end=2026-03-31")
    assert "Net: PKR 100" in page.text
    assert client.get("/academy/reports?kind=payment&start=2026-03-01&end=2026-03-31&export=csv").headers["content-type"].startswith("text/csv")
    assert client.get("/academy/reports?kind=payment&start=2026-03-01&end=2026-03-31&export=pdf").content.startswith(b"%PDF")
    assert "No records" in client.get("/academy/reports?start=2030-01-01&end=2030-01-02").text
    assert "YYYY-MM-DD" in client.get("/academy/reports?start=oops&end=2030-01-02").text
    assert "Choose the course" in client.get("/academy/reports?start=2026-01-01&end=2026-02-01&course_id=abc").text


def test_profile_page_saves_and_serves_the_logo(admin_client, uploads, monkeypatch):
    client, ids = admin_client
    monkeypatch.setattr("app.routes.catalog.data_path", lambda name: str(uploads / name))
    assert "City Academy" in client.get("/academy/profile").text
    files = {"logo": ("logo.png", PNG, "image/png")}
    saved = client.post("/academy/profile", data=FORM, files=files)
    assert "Profile saved." in saved.text
    name = get_profile(ids["academy"])["logo_path"].split("/")[-1]
    assert client.get(f"/logos/{name}").content == PNG
    assert client.get("/logos/../../secret.key").status_code in (404, 400)
    bad = client.post("/academy/profile", data=FORM, files={"logo": ("x.gif", b"GIF89a", "image/gif")})
    assert "JPG or PNG" in bad.text


def test_reports_and_profile_need_an_approved_academy_admin(database):
    client = TestClient(app)
    assert client.get("/academy/reports", follow_redirects=False).status_code == 303
    assert client.get("/academy/profile", follow_redirects=False).status_code == 303
