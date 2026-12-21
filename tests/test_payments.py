"""Tests for payment recording, receipts, and online payment attempts."""

import datetime

import pytest

from app.database import get_connection, init_db
from app.errors import NotFoundError, ValidationError
from app.services.accounts import create_user
from app.services.enrollment import create_enrollment
from app.services.payments import record_payment, save_payment_attempt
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
    """Insert one academy, staff, student, course, batch, and pending enrollment."""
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
    return {
        "admin_id": admin_id,
        "desk_id": desk_id,
        "teacher_id": teacher_id,
        "student_id": student_id,
        "academy_id": academy_id,
        "enrollment_id": enrollment_id,
    }


def _fetch_one(sql, params=()):
    """Run one SELECT query and return the first row."""
    connection = get_connection()
    try:
        return connection.execute(sql, params).fetchone()
    finally:
        connection.close()


def _fetch_all(sql, params=()):
    """Run one SELECT query and return all rows."""
    connection = get_connection()
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def _execute(sql, params=()):
    """Run one write statement and commit it."""
    connection = get_connection()
    try:
        connection.execute(sql, params)
        connection.commit()
    finally:
        connection.close()


def test_record_cash_payment_creates_receipt_audit_and_notification():
    """Cash payment marks enrollment active and saves payment, receipt, audit, and notice."""
    world = _make_world()
    receipt_id = record_payment(
        world["enrollment_id"], 5000, "cash", staff_id=world["desk_id"], reference="  desk-01  "
    )
    receipt = _fetch_one("SELECT * FROM receipts WHERE id = ?", (receipt_id,))
    payment = _fetch_one("SELECT * FROM payments WHERE id = ?", (receipt["payment_id"],))
    enrollment = _fetch_one("SELECT status FROM enrollments WHERE id = ?", (world["enrollment_id"],))
    audit = _fetch_one("SELECT * FROM audit_log WHERE action = 'record_payment'")
    notices = _fetch_all("SELECT message FROM notifications WHERE user_id = ?", (world["student_id"],))

    assert receipt["number"] == f"AH-{current_time()[:4]}-{payment['id']:06d}"
    assert len(receipt["token"]) >= 32
    assert payment["amount"] == 5000
    assert payment["method"] == "cash"
    assert payment["status"] == "paid"
    assert payment["reference"] == "desk-01"
    assert payment["staff_id"] == world["desk_id"]
    assert enrollment["status"] == "active"
    assert audit["user_id"] == world["desk_id"]
    assert receipt["number"] in audit["item"]
    assert len(notices) == 2
    assert receipt["number"] in notices[-1]["message"]


def test_record_online_payment_uses_student_in_audit_and_trims_blank_ref():
    """Online payment needs no staff id and stores blank references as NULL."""
    world = _make_world()
    receipt_id = record_payment(world["enrollment_id"], 5000, "jazzcash", reference="   ")
    receipt = _fetch_one("SELECT * FROM receipts WHERE id = ?", (receipt_id,))
    payment = _fetch_one("SELECT * FROM payments WHERE id = ?", (receipt["payment_id"],))
    audit = _fetch_one("SELECT user_id FROM audit_log WHERE action = 'record_payment'")

    assert payment["method"] == "jazzcash"
    assert payment["staff_id"] is None
    assert payment["reference"] is None
    assert audit["user_id"] == world["student_id"]


def test_record_payment_enforces_staff_role_and_academy():
    """Cash requires active staff linked to that academy; admin of own academy works."""
    world = _make_world()
    other_admin = create_user("Admin Two", "admin2@test.com", "03004444441", "Pass1234", "academy_admin")
    other_desk = create_user("Desk Two", "desk2@test.com", "03004444442", "Pass1234", "front_desk")
    connection = get_connection()
    try:
        other_academy = _insert_academy(connection, other_admin, "Other Academy")
        connection.execute(
            "INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)",
            (other_academy, other_desk),
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(ValidationError, match="staff member"):
        record_payment(world["enrollment_id"], 5000, "cash")
    with pytest.raises(NotFoundError):
        record_payment(world["enrollment_id"], 5000, "cash", staff_id=99999)
    with pytest.raises(ValidationError, match="academy admin or front desk"):
        record_payment(world["enrollment_id"], 5000, "cash", staff_id=world["teacher_id"])
    with pytest.raises(ValidationError, match="not linked"):
        record_payment(world["enrollment_id"], 5000, "cash", staff_id=other_admin)
    with pytest.raises(ValidationError, match="not linked"):
        record_payment(world["enrollment_id"], 5000, "cash", staff_id=other_desk)

    assert record_payment(world["enrollment_id"], 5000, "cash", staff_id=world["admin_id"]) > 0


def test_record_payment_rejects_bad_inputs_and_missing_enrollment():
    """Reject wrong amounts, invalid methods, overly long references, and bad ids."""
    world = _make_world()
    eid = world["enrollment_id"]
    for bad_amount in (4999, -1, True, 5000.0):
        with pytest.raises(ValidationError):
            record_payment(eid, bad_amount, "jazzcash")
    with pytest.raises(ValidationError, match="payment method"):
        record_payment(eid, 5000, "card")
    with pytest.raises(ValidationError):
        record_payment(eid, 5000, "jazzcash", reference="x" * 101)
    with pytest.raises(ValidationError):
        record_payment(0, 5000, "jazzcash")
    with pytest.raises(ValidationError):
        record_payment(eid, 5000, "cash", staff_id=True)
    with pytest.raises(NotFoundError):
        record_payment(99999, 5000, "jazzcash")


def test_record_payment_blocks_already_active_and_duplicate_paid():
    """Reject paying an active enrollment or one that already has a paid row."""
    world = _make_world()
    record_payment(world["enrollment_id"], 5000, "jazzcash")
    with pytest.raises(ValidationError, match="already paid and active"):
        record_payment(world["enrollment_id"], 5000, "jazzcash")

    batch = _fetch_one("SELECT batch_id FROM enrollments WHERE id = ?", (world["enrollment_id"],))
    connection = get_connection()
    try:
        second_eid = connection.execute(
            "INSERT INTO enrollments (student_id, batch_id, status, created_at) VALUES (?, ?, 'pending', ?)",
            (world["student_id"], batch["batch_id"], current_time()),
        ).lastrowid
        connection.execute(
            "INSERT INTO payments (enrollment_id, amount, method, status, created_at) VALUES (?, 5000, 'bank', 'paid', ?)",
            (second_eid, current_time()),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(ValidationError, match="completed payment"):
        record_payment(second_eid, 5000, "bank")


def test_record_payment_blocks_expired_hold_without_saving_payment():
    """A 25-hour-old hold without an unconfirmed attempt cannot be paid."""
    world = _make_world()
    _execute(
        "UPDATE enrollments SET created_at = ? WHERE id = ?",
        (_hours_ago(25), world["enrollment_id"]),
    )
    with pytest.raises(ValidationError, match="cancelled or expired"):
        record_payment(world["enrollment_id"], 5000, "cash", staff_id=world["desk_id"])
    assert _fetch_all("SELECT id FROM payments") == []
    assert _fetch_all("SELECT id FROM receipts") == []


def test_save_payment_attempt_declined_unconfirmed_and_later_payment():
    """Attempts keep the hold pending, and unconfirmed protects it past 24 hours."""
    world = _make_world()
    eid = world["enrollment_id"]

    declined_id = save_payment_attempt(eid, 5000, "easypaisa", "declined", "EP-1")
    unconfirmed_id = save_payment_attempt(eid, 5000, "bank", "unconfirmed", "BK-2")

    declined = _fetch_one("SELECT status, staff_id FROM payments WHERE id = ?", (declined_id,))
    unconfirmed = _fetch_one("SELECT status, method FROM payments WHERE id = ?", (unconfirmed_id,))
    enrollment = _fetch_one("SELECT status FROM enrollments WHERE id = ?", (eid,))
    notices = _fetch_all("SELECT message FROM notifications WHERE user_id = ?", (world["student_id"],))

    assert declined["status"] == "declined"
    assert declined["staff_id"] is None
    assert unconfirmed["status"] == "unconfirmed"
    assert unconfirmed["method"] == "bank"
    assert enrollment["status"] == "pending"
    assert _fetch_all("SELECT id FROM receipts") == []
    assert "declined" in notices[-2]["message"]
    assert "unconfirmed" in notices[-1]["message"]

    _execute("UPDATE enrollments SET created_at = ? WHERE id = ?", (_hours_ago(25), eid))
    receipt_id = record_payment(eid, 5000, "bank", reference="BK-2")
    assert receipt_id > 0
    assert _fetch_one("SELECT status FROM enrollments WHERE id = ?", (eid,))["status"] == "active"
    settled = _fetch_one("SELECT status FROM payments WHERE id = ?", (unconfirmed_id,))
    assert settled["status"] == "paid"
    assert len(_fetch_all("SELECT id FROM payments WHERE reference = 'BK-2'")) == 1


def test_save_payment_attempt_validation():
    """Attempts allow only online methods, declined/unconfirmed status, and exact fee."""
    world = _make_world()
    eid = world["enrollment_id"]
    with pytest.raises(ValidationError, match="payment method"):
        save_payment_attempt(eid, 5000, "cash", "declined", "C-1")
    with pytest.raises(ValidationError, match="declined or unconfirmed"):
        save_payment_attempt(eid, 5000, "jazzcash", "paid", "JC-1")
    with pytest.raises(ValidationError, match="course fee"):
        save_payment_attempt(eid, 4000, "jazzcash", "declined", "JC-1")
    with pytest.raises(NotFoundError):
        save_payment_attempt(99999, 5000, "jazzcash", "declined", "JC-1")


def test_unconfirmed_attempt_can_become_declined_without_duplicates():
    """Updating an unconfirmed reference to declined edits that row in place."""
    world = _make_world()
    eid = world["enrollment_id"]
    first_id = save_payment_attempt(eid, 5000, "jazzcash", "unconfirmed", "JC-99")
    same_id = save_payment_attempt(eid, 5000, "jazzcash", "declined", "JC-99")
    assert same_id == first_id
    row = _fetch_one("SELECT status FROM payments WHERE id = ?", (first_id,))
    assert row["status"] == "declined"
    assert len(_fetch_all("SELECT id FROM payments WHERE reference = 'JC-99'")) == 1