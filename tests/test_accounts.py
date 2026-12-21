"""Tests for accounts, sessions, notifications, and the shared database."""

import sqlite3

import bcrypt
import pytest

from app.auth import get_academy_id, require_role
from app.database import get_connection, init_db, log_action
from app.errors import NotAllowedError, PasswordChangeRequired, ValidationError
from app.services.accounts import change_password, create_user, list_teachers, login_user
from app.services.notifications import notify
from app.utils import current_time


class SessionRequest:
    """A small stand-in that only stores the session dictionary."""

    def __init__(self):
        self.session = {}


@pytest.fixture
def database(tmp_path, monkeypatch):
    """Create a fresh database file for one test."""
    db_file = tmp_path / "accounts.db"
    monkeypatch.setenv("ACADEMYHUB_DB", str(db_file))
    init_db()
    return str(db_file)


def test_create_user_stores_a_hash_and_a_local_mobile(database):
    """A student is saved with a bcrypt hash, not the original password."""
    user_id = create_user(
        "Ali Rahman",
        "Ali@Example.com",
        "+923001112233",
        "academy1",
        "student",
        "1st Year",
    )
    connection = get_connection()
    try:
        row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        connection.close()
    assert row["email"] == "ali@example.com"
    assert row["mobile"] == "03001112233"
    assert row["password_hash"] != "academy1"
    assert bcrypt.checkpw(b"academy1", row["password_hash"].encode("utf-8"))


def test_duplicate_email_tells_the_person_to_log_in(database):
    """The second account with the same email is refused."""
    create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student", "1st Year")
    with pytest.raises(ValidationError) as caught:
        create_user("Ali Rahman", "ali@example.com", "03001112244", "academy1", "student")
    assert "Log in" in str(caught.value)


def test_walk_in_can_omit_email_and_password(database):
    """Two walk-in students may both have no email and no password."""
    first = create_user("Sara", None, "03001110001", None, "student", "9th")
    second = create_user("Hina", None, "03001110002", None, "student", "10th")
    assert first != second


def test_bad_password_is_refused(database):
    """A password without a digit never reaches the database."""
    with pytest.raises(ValidationError):
        create_user("Ali Rahman", "ali@example.com", "03001112233", "academic", "student")


def test_list_teachers_returns_only_active_teachers(database):
    """Front desk staff and blocked teachers are left out."""
    teacher_id = create_user("Ayesha Khan", "ayesha@example.com", "03002220001", "academy1", "teacher")
    desk_id = create_user("Front Desk", "desk@example.com", "03002220002", "academy1", "front_desk")
    admin_id = create_user("Academy Admin", "admin@example.com", "03002220003", "academy1", "academy_admin")
    academy_id = _academy(admin_id)
    _staff(academy_id, teacher_id, "BS Computer Science", "Programming", "3 years")
    _staff(academy_id, desk_id, "", "", "")
    teachers = list_teachers(academy_id)
    assert teachers == [{"id": teacher_id, "name": "Ayesha Khan"}]


def test_notify_saves_a_pending_row_and_ignores_a_bad_user(database):
    """A real user gets a pending notice, and a missing user does not raise."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    notify(user_id, "Your seat is held.")
    notify(9999, "This person does not exist.")
    notify(user_id, "   ")
    connection = get_connection()
    try:
        rows = connection.execute("SELECT message, status FROM notifications").fetchall()
    finally:
        connection.close()
    assert len(rows) == 1
    assert rows[0]["message"] == "Your seat is held."
    assert rows[0]["status"] == "pending"


def test_log_action_stays_inside_the_caller_transaction(database):
    """A rollback removes the audit row, because log_action does not commit."""
    user_id = create_user("Platform Admin", "platform@example.com", "03001110009", "academy1", "platform_admin")
    connection = get_connection()
    try:
        log_action(connection, user_id, "approve_academy", "academy 1")
        connection.rollback()
        count = connection.execute("SELECT COUNT(*) AS total FROM audit_log").fetchone()["total"]
    finally:
        connection.close()
    assert count == 0


def test_schema_rejects_an_unknown_role(database):
    """The database itself refuses a role that is not in the fixed list."""
    connection = get_connection()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO users (name, role) VALUES (?, ?)",
                ("Bad Role", "parent"),
            )
    finally:
        connection.close()


def test_require_role_sends_a_signed_out_visitor_to_log_in(database):
    """No session means the person is not logged in."""
    with pytest.raises(NotAllowedError) as caught:
        require_role(SessionRequest(), "student")
    assert caught.value.logged_in is False


def test_require_role_blocks_the_wrong_role(database):
    """A student who opens a platform page is signed in but not allowed."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    request = _signed_in(user_id)
    with pytest.raises(NotAllowedError) as caught:
        require_role(request, "platform_admin")
    assert caught.value.logged_in is True


def test_require_role_returns_the_shared_user_fields(database):
    """A matching role returns id, name, email, role, and must_change_password."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    user = require_role(_signed_in(user_id), "student")
    assert user["id"] == user_id
    assert user["name"] == "Ali Rahman"
    assert user["email"] == "ali@example.com"
    assert user["role"] == "student"
    assert user["must_change_password"] == 0


def test_old_session_version_is_rejected(database):
    """Logging out bumps the stored version, so the old cookie stops working."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    connection = get_connection()
    try:
        connection.execute("UPDATE users SET session_version = 1 WHERE id = ?", (user_id,))
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(NotAllowedError) as caught:
        require_role(_signed_in(user_id), "student")
    assert caught.value.logged_in is False


def test_get_academy_id_for_admin_desk_and_student(database):
    """Admins and front desk resolve to their academy. A student does not."""
    admin_id = create_user("Academy Admin", "admin@example.com", "03002220003", "academy1", "academy_admin")
    desk_id = create_user("Front Desk", "desk@example.com", "03002220002", "academy1", "front_desk")
    student_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    academy_id = _academy(admin_id)
    _staff(academy_id, desk_id, "", "", "")
    assert get_academy_id({"id": admin_id, "role": "academy_admin"}) == academy_id
    assert get_academy_id({"id": desk_id, "role": "front_desk"}) == academy_id
    with pytest.raises(NotAllowedError):
        get_academy_id({"id": student_id, "role": "student"})


def test_login_accepts_the_right_password(database):
    """The same password used at registration opens the account."""
    create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student", "1st Year")
    user = login_user("ALI@example.com", "academy1")
    assert user["email"] == "ali@example.com"
    assert user["role"] == "student"


def test_login_uses_one_message_for_a_bad_email_or_password(database):
    """A missing account and a wrong password look the same."""
    create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    with pytest.raises(ValidationError) as missing:
        login_user("nobody@example.com", "academy1")
    with pytest.raises(ValidationError) as wrong:
        login_user("ali@example.com", "academy12")
    assert str(missing.value) == str(wrong.value)


def test_five_failures_lock_the_account_for_fifteen_minutes(database):
    """The fifth wrong password locks the account, and the next try says so."""
    create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    for _ in range(5):
        with pytest.raises(ValidationError):
            login_user("ali@example.com", "wrong123")
    with pytest.raises(ValidationError) as caught:
        login_user("ali@example.com", "academy1")
    assert "locked until" in str(caught.value)


def test_inactive_account_cannot_log_in(database):
    """A blocked account is refused even when the password is right."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    _set_status(user_id, "blocked")
    with pytest.raises(ValidationError) as caught:
        login_user("ali@example.com", "academy1")
    assert "not active" in str(caught.value)


def test_change_password_replaces_the_hash_and_the_session(database):
    """The old password stops working and the session version moves forward."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    version = change_password(user_id, "academy1", "academy2")
    assert version == 1
    login_user("ali@example.com", "academy2")
    with pytest.raises(ValidationError):
        login_user("ali@example.com", "academy1")


def test_idle_session_is_rejected(database):
    """Thirty minutes without a visit ends the session."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    request = _signed_in(user_id)
    request.session["last_seen"] = "2020-01-01 00:00:00"
    with pytest.raises(NotAllowedError) as caught:
        require_role(request, "student")
    assert caught.value.logged_in is False


def test_password_change_blocks_other_pages(database):
    """A temporary password can open only the change-password page."""
    user_id = create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    _force_password_change(user_id)
    blocked = _on_path(user_id, "/dashboard")
    with pytest.raises(PasswordChangeRequired):
        require_role(blocked, "student")
    allowed = _on_path(user_id, "/change-password")
    user = require_role(allowed, "student")
    assert user["must_change_password"] == 1


def test_register_login_and_logout_pages(database):
    """A new student can register, open the dashboard, and log out."""
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    registered = client.post(
        "/register",
        data={
            "name": "Ali Rahman",
            "email": "ali@example.com",
            "mobile": "03001112233",
            "password": "academy1",
            "level": "1st Year",
        },
        follow_redirects=True,
    )
    assert "Your account is ready" in registered.text
    signed_in = client.post(
        "/login",
        data={"email": "ali@example.com", "password": "academy1"},
        follow_redirects=True,
    )
    assert "Dashboard" in signed_in.text
    assert "My courses" in signed_in.text
    old_cookie = client.cookies.get("session")
    client.get("/logout", follow_redirects=True)
    client.cookies.set("session", old_cookie)
    after = client.get("/dashboard", follow_redirects=False)
    assert after.status_code == 303
    assert after.headers["location"] == "/login"


def test_submit_academy_saves_the_admin_and_the_academy_together(database):
    """A valid application creates a pending academy and an academy admin."""
    from app.services.platform_admin import get_registration, submit_academy

    academy_id = submit_academy(_applicant(), _application(), _document())
    saved = get_registration(academy_id)
    assert saved["status"] == "pending"
    assert saved["area"] == "Hayatabad"
    assert saved["admin_email"] == "owner@example.com"
    assert saved["document_path"].endswith(".png")
    _delete_upload(saved["document_path"])


def test_failed_academy_registration_keeps_neither_user_nor_file(database):
    """A repeated email rolls back the academy and deletes the upload."""
    import os

    from app.services.platform_admin import submit_academy
    from app.utils import data_path

    create_user("Owner", "owner@example.com", "03006660001", "academy1", "academy_admin")
    folder = data_path("uploads")
    before = set(os.listdir(folder)) if os.path.isdir(folder) else set()
    with pytest.raises(ValidationError) as caught:
        submit_academy(_applicant(), _application(), _document())
    after = set(os.listdir(folder)) if os.path.isdir(folder) else set()
    assert "Log in" in str(caught.value)
    assert before == after
    connection = get_connection()
    try:
        count = connection.execute("SELECT COUNT(*) AS total FROM academies").fetchone()["total"]
    finally:
        connection.close()
    assert count == 0


def test_approve_and_reject_write_an_audit_row_and_a_notice(database):
    """A platform admin can approve one academy and must give a reason to reject another."""
    from app.services.platform_admin import approve_academy, reject_academy, submit_academy

    platform_id = create_user("Platform Admin", "platform@example.com", "03001110009", "academy1", "platform_admin")
    approved_id = submit_academy(_applicant(), _application(), _document())
    rejected_id = submit_academy(
        _applicant("other@example.com", "03006660002"),
        _application("West Academy"),
        _document(),
    )
    approve_academy(approved_id, platform_id)
    with pytest.raises(ValidationError):
        reject_academy(rejected_id, platform_id, "  ")
    reject_academy(rejected_id, platform_id, "The document is unreadable.")
    connection = get_connection()
    try:
        approved = connection.execute("SELECT status FROM academies WHERE id = ?", (approved_id,)).fetchone()
        rejected = connection.execute(
            "SELECT status, reject_reason FROM academies WHERE id = ?",
            (rejected_id,),
        ).fetchone()
        audits = connection.execute("SELECT action FROM audit_log ORDER BY id").fetchall()
        notices = connection.execute("SELECT COUNT(*) AS total FROM notifications").fetchone()["total"]
        documents = connection.execute("SELECT document_path FROM academies").fetchall()
    finally:
        connection.close()
    assert approved["status"] == "approved"
    assert rejected["status"] == "rejected"
    assert rejected["reject_reason"] == "The document is unreadable."
    assert [row["action"] for row in audits] == ["approve_academy", "reject_academy"]
    assert notices == 2
    for row in documents:
        _delete_upload(row["document_path"])


def test_platform_pages_hide_registrations_from_a_student(database):
    """Only a platform admin can open the review list and approve an academy."""
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.platform_admin import submit_academy

    academy_id = submit_academy(_applicant(), _application(), _document())
    create_user("Platform Admin", "platform@example.com", "03001110009", "academy1", "platform_admin")
    create_user("Ali Rahman", "ali@example.com", "03001112233", "academy1", "student")
    client = TestClient(app)
    client.post("/login", data={"email": "ali@example.com", "password": "academy1"})
    denied = client.get("/platform/registrations")
    assert denied.status_code == 403
    client.get("/logout")
    client.post("/login", data={"email": "platform@example.com", "password": "academy1"})
    listed = client.get("/platform/registrations")
    assert "City Academy" in listed.text
    decided = client.post(f"/platform/registrations/{academy_id}/approve", follow_redirects=True)
    assert "The academy is approved" in decided.text
    _delete_registration_uploads()


def test_create_staff_gives_a_temporary_password(database):
    """A new teacher must change the password that is shown once."""
    from app.services.accounts import create_staff

    admin_id = create_user("Academy Admin", "admin@example.com", "03002220003", "academy1", "academy_admin")
    academy_id = _academy(admin_id)
    result = create_staff(
        academy_id,
        "Ayesha Khan",
        "ayesha@example.com",
        "03002220001",
        "teacher",
        "BS Computer Science",
        "Programming",
        "3 years",
    )
    assert result["temporary_password"]
    assert result["linked"] is False
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT must_change_password FROM users WHERE id = ?",
            (result["user_id"],),
        ).fetchone()
    finally:
        connection.close()
    assert row["must_change_password"] == 1
    teachers = list_teachers(academy_id)
    assert teachers == [{"id": result["user_id"], "name": "Ayesha Khan"}]


def test_existing_teacher_is_linked_only_after_confirmation(database):
    """The same teacher email is not copied. The admin confirms the link."""
    from app.services.accounts import create_staff

    admin_id = create_user("Academy Admin", "admin@example.com", "03002220003", "academy1", "academy_admin")
    teacher_id = create_user("Ayesha Khan", "ayesha@example.com", "03002220001", "academy1", "teacher")
    academy_id = _academy(admin_id)
    pending = create_staff(
        academy_id, "Ayesha Khan", "ayesha@example.com", "03002220001", "teacher", "BS", "Math", "2 years"
    )
    assert pending["needs_confirmation"] is True
    assert pending["user_id"] == teacher_id
    linked = create_staff(
        academy_id,
        "Ayesha Khan",
        "ayesha@example.com",
        "03002220001",
        "teacher",
        "BS",
        "Math",
        "2 years",
        confirm_link=True,
    )
    assert linked["linked"] is True
    assert linked["temporary_password"] is None
    with pytest.raises(ValidationError) as caught:
        create_staff(academy_id, "Ali", "ali@example.com", "03001112233", "student", "", "", "")
    assert "front desk" in str(caught.value)


def test_teacher_with_a_class_cannot_be_deactivated(database, monkeypatch):
    """Deactivation waits until the teacher's classes at this academy are reassigned."""
    from app.errors import NotFoundError
    from app.services.accounts import create_staff, deactivate_staff, update_staff

    admin_id = create_user("Academy Admin", "admin@example.com", "03002220003", "academy1", "academy_admin")
    academy_id = _academy(admin_id)
    created = create_staff(
        academy_id, "Ayesha Khan", "ayesha@example.com", "03002220001", "teacher", "BS", "Math", "2 years"
    )
    teacher_id = created["user_id"]
    monkeypatch.setattr(
        "app.services.accounts.get_teacher_batches",
        lambda teacher_id: [{"academy_id": academy_id, "batch_id": 4}],
    )
    with pytest.raises(ValidationError) as caught:
        deactivate_staff(academy_id, teacher_id)
    assert "Reassign" in str(caught.value)
    monkeypatch.setattr("app.services.accounts.get_teacher_batches", lambda teacher_id: [])
    update_staff(academy_id, teacher_id, "Ayesha Ali", "03002220009", "MS", "Physics", "4 years")
    deactivate_staff(academy_id, teacher_id)
    with pytest.raises(NotFoundError):
        deactivate_staff(academy_id + 50, teacher_id)
    connection = get_connection()
    try:
        status = connection.execute("SELECT status FROM users WHERE id = ?", (teacher_id,)).fetchone()["status"]
    finally:
        connection.close()
    assert status == "deactivated"


def test_unapproved_academy_cannot_open_staff(database):
    """A pending academy admin is signed in but cannot manage staff."""
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.platform_admin import submit_academy

    submit_academy(_applicant(), _application(), _document())
    client = TestClient(app)
    client.post("/login", data={"email": "owner@example.com", "password": "academy1"})
    denied = client.get("/academy/staff")
    assert denied.status_code == 403
    _delete_registration_uploads()


def _applicant(email="owner@example.com", mobile="03006660001"):
    """Build an academy applicant."""
    return {"name": "Hina Shah", "email": email, "mobile": mobile, "password": "academy1"}


def _application(name="City Academy"):
    """Build a complete academy application."""
    return {
        "name": name,
        "area": "Hayatabad",
        "city": "Peshawar",
        "address": "Phase 6, Hayatabad",
        "contact": "0915000000",
        "email": "office@city.test",
        "programs": ["Computer Science"],
        "description": "Evening classes for intermediate students.",
        "working_hours": "Mon-Sat 15:00-20:00",
    }


def _document():
    """Build a tiny PNG upload."""
    return {"filename": "proof.png", "content": b"png-bytes"}


def _delete_upload(name):
    """Remove one test upload so the project folder stays clean."""
    import os

    from app.utils import data_path

    path = os.path.join(data_path("uploads"), name)
    if os.path.isfile(path):
        os.remove(path)


def _delete_registration_uploads():
    """Remove every document saved by the page test."""
    connection = get_connection()
    try:
        rows = connection.execute("SELECT document_path FROM academies").fetchall()
    finally:
        connection.close()
    for row in rows:
        _delete_upload(row["document_path"])


def _set_status(user_id, status):
    """Change one account status for a login test."""
    connection = get_connection()
    try:
        connection.execute("UPDATE users SET status = ? WHERE id = ?", (status, user_id))
        connection.commit()
    finally:
        connection.close()


def _force_password_change(user_id):
    """Mark an account so the next page must be the password form."""
    connection = get_connection()
    try:
        connection.execute(
            "UPDATE users SET must_change_password = 1 WHERE id = ?",
            (user_id,),
        )
        connection.commit()
    finally:
        connection.close()


def _on_path(user_id, path):
    """Build a signed-in request aimed at one page."""
    request = _signed_in(user_id)
    request.url = type("Address", (), {"path": path})()
    return request


def _signed_in(user_id):
    """Build a request whose session matches a new active user."""
    request = SessionRequest()
    request.session["user_id"] = user_id
    request.session["session_version"] = 0
    request.session["last_seen"] = current_time()
    return request


def _academy(admin_id):
    """Insert one approved academy and return its id."""
    connection = get_connection()
    try:
        cursor = connection.execute(
            """
            INSERT INTO academies (
                admin_id, name, area, city, address, contact, email, programs,
                description, working_hours, status
            )
            VALUES (?, 'City Academy', 'University Town', 'Peshawar', 'Jamrud Road',
                    '0915700000', 'office@cityacademy.test', 'Computer Science',
                    'Demo academy', 'Mon-Sat 14:00-20:00', 'approved')
            """,
            (admin_id,),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        connection.close()


def _staff(academy_id, user_id, qualification, subjects, experience):
    """Link one person to an academy."""
    connection = get_connection()
    try:
        connection.execute(
            """
            INSERT INTO academy_staff (academy_id, user_id, qualification, subjects, experience)
            VALUES (?, ?, ?, ?, ?)
            """,
            (academy_id, user_id, qualification, subjects, experience),
        )
        connection.commit()
    finally:
        connection.close()
