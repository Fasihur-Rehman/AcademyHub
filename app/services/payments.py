"""Payment recording, receipts, and failed or unconfirmed online attempts."""

import datetime
import secrets

from app.database import get_connection, log_action
from app.errors import NotAllowedError, NotFoundError, ValidationError
from app.services.accounts import create_user
from app.services.catalog import seats_left
from app.services.enrollment import (
    HOLD_HOURS,
    TIME_FORMAT,
    create_enrollment,
    expire_old_holds,
)
from app.services.notifications import notify
from app.utils import current_time
from app.validators import LEVELS, check_mobile, check_name

ALL_METHODS = ("cash", "jazzcash", "easypaisa", "bank")
ONLINE_METHODS = ("jazzcash", "easypaisa", "bank")
ATTEMPT_STATUSES = ("declined", "unconfirmed")
MAX_REFERENCE_LENGTH = 100


def record_payment(enrollment_id, amount, method, staff_id=None, reference=None):
    """Save a paid payment, activate the enrollment, issue a receipt, and return receipt id."""
    _require_positive_id(enrollment_id, "enrollment")
    clean_method = _check_method(method, ALL_METHODS)
    _check_amount(amount)
    clean_ref = _clean_reference(reference)
    if clean_method == "cash" and staff_id is None:
        raise ValidationError("Cash payments must be recorded by an academy staff member.")
    if staff_id is not None:
        _require_positive_id(staff_id, "staff account")

    now = current_time()
    connection = get_connection()
    committed = False
    try:
        connection.execute("BEGIN IMMEDIATE")
        expire_old_holds(connection)
        enrollment = _load_enrollment(connection, enrollment_id)
        _check_payable(connection, enrollment, amount)
        if staff_id is not None:
            _check_staff(connection, staff_id, enrollment["academy_id"])
        payment_id = _settle_or_insert_payment(
            connection, enrollment_id, amount, clean_method, clean_ref, staff_id, now
        )
        connection.execute(
            "UPDATE enrollments SET status = 'active' WHERE id = ?",
            (enrollment_id,),
        )
        receipt_id, receipt_number = _insert_receipt(connection, payment_id, now)
        actor_id = staff_id if staff_id is not None else enrollment["student_id"]
        log_action(
            connection,
            actor_id,
            "record_payment",
            f"Enrollment #{enrollment_id} paid Rs. {amount} via {clean_method}, receipt {receipt_number}",
        )
        connection.commit()
        committed = True
    finally:
        if not committed and connection.in_transaction:
            connection.rollback()
        connection.close()

    notify(
        enrollment["student_id"],
        f"Payment of Rs. {amount} received for {enrollment['course_name']} "
        f"({enrollment['batch_name']}). Receipt {receipt_number} is ready.",
    )
    return receipt_id


def save_payment_attempt(enrollment_id, amount, method, status, reference):
    """Save a declined or unconfirmed online payment attempt and return payment id."""
    _require_positive_id(enrollment_id, "enrollment")
    clean_method = _check_method(method, ONLINE_METHODS)
    if status not in ATTEMPT_STATUSES:
        raise ValidationError("A payment attempt status must be declined or unconfirmed.")
    _check_amount(amount)
    clean_ref = _clean_reference(reference)

    now = current_time()
    connection = get_connection()
    committed = False
    try:
        connection.execute("BEGIN IMMEDIATE")
        expire_old_holds(connection)
        enrollment = _load_enrollment(connection, enrollment_id)
        _check_payable(connection, enrollment, amount)
        payment_id = _update_or_insert_attempt(
            connection, enrollment_id, amount, clean_method, status, clean_ref, now
        )
        log_action(
            connection,
            enrollment["student_id"],
            f"payment_{status}",
            f"Enrollment #{enrollment_id} {clean_method} attempt Rs. {amount} ({status})",
        )
        connection.commit()
        committed = True
    finally:
        if not committed and connection.in_transaction:
            connection.rollback()
        connection.close()

    _notify_attempt(enrollment, clean_method, status)
    return payment_id


def _require_positive_id(value, label):
    """Reject missing or non-positive integer ids."""
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValidationError(f"Choose a valid {label} before recording a payment.")


def _check_method(method, allowed):
    """Validate and return a payment method name."""
    if method not in allowed:
        joined = ", ".join(allowed)
        raise ValidationError(f"Choose a valid payment method: {joined}.")
    return method


def _check_amount(amount):
    """Require a whole-rupee non-negative integer amount."""
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 0:
        raise ValidationError("Enter the payment amount as a whole rupee number.")


def _clean_reference(reference):
    """Trim an optional reference string and reject overly long values."""
    if reference is None or not str(reference).strip():
        return None
    clean = str(reference).strip()
    if len(clean) > MAX_REFERENCE_LENGTH:
        raise ValidationError(f"Keep the payment reference under {MAX_REFERENCE_LENGTH} characters.")
    return clean


def _load_enrollment(connection, enrollment_id):
    """Fetch enrollment details with course fee and academy info."""
    row = connection.execute(
        """
        SELECT enrollments.id, enrollments.student_id, enrollments.status,
               batches.name AS batch_name,
               courses.name AS course_name, courses.fee,
               academies.id AS academy_id
        FROM enrollments
        JOIN batches ON batches.id = enrollments.batch_id
        JOIN courses ON courses.id = batches.course_id
        JOIN academies ON academies.id = courses.academy_id
        WHERE enrollments.id = ?
        """,
        (enrollment_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("This enrollment was not found. Check the enrollment ID and try again.")
    return row


def _check_payable(connection, enrollment, amount):
    """Verify the enrollment is still pending, unpaid, and matches the course fee."""
    if enrollment["status"] == "active":
        raise ValidationError("This enrollment is already paid and active.")
    if enrollment["status"] == "cancelled":
        raise ValidationError("This enrollment hold was cancelled or expired. Enroll again first.")
    already_paid = connection.execute(
        "SELECT 1 FROM payments WHERE enrollment_id = ? AND status = 'paid'",
        (enrollment["id"],),
    ).fetchone()
    if already_paid is not None:
        raise ValidationError("This enrollment already has a completed payment.")
    if amount != enrollment["fee"]:
        raise ValidationError(
            f"Payment amount must match the course fee of Rs. {enrollment['fee']}."
        )


def _check_staff(connection, staff_id, academy_id):
    """Ensure the staff user is active and belongs to this enrollment's academy."""
    staff = connection.execute(
        "SELECT role, status FROM users WHERE id = ?",
        (staff_id,),
    ).fetchone()
    if staff is None:
        raise NotFoundError("The staff account was not found.")
    if staff["status"] != "active" or staff["role"] not in ("academy_admin", "front_desk"):
        raise ValidationError("Only an active academy admin or front desk user can record cash.")
    if staff["role"] == "academy_admin":
        linked = connection.execute(
            "SELECT 1 FROM academies WHERE id = ? AND admin_id = ?",
            (academy_id, staff_id),
        ).fetchone()
    else:
        linked = connection.execute(
            "SELECT 1 FROM academy_staff WHERE academy_id = ? AND user_id = ?",
            (academy_id, staff_id),
        ).fetchone()
    if linked is None:
        raise ValidationError("This staff account is not linked to the enrollment's academy.")


def _find_unconfirmed(connection, enrollment_id, reference):
    """Find an unconfirmed payment row matching this enrollment and reference."""
    if reference is None:
        return None
    return connection.execute(
        """
        SELECT id FROM payments
        WHERE enrollment_id = ? AND reference = ? AND status = 'unconfirmed'
        ORDER BY id DESC LIMIT 1
        """,
        (enrollment_id, reference),
    ).fetchone()


def _settle_or_insert_payment(connection, enrollment_id, amount, method, reference, staff_id, now):
    """Turn a matching unconfirmed row into paid, or insert a new paid row."""
    existing = _find_unconfirmed(connection, enrollment_id, reference)
    if existing is not None:
        connection.execute(
            """
            UPDATE payments
            SET status = 'paid', amount = ?, method = ?, staff_id = ?, created_at = ?
            WHERE id = ?
            """,
            (amount, method, staff_id, now, existing["id"]),
        )
        return existing["id"]
    return _insert_payment(
        connection, enrollment_id, amount, method, "paid", reference, staff_id, now
    )


def _update_or_insert_attempt(connection, enrollment_id, amount, method, status, reference, now):
    """Update a matching unconfirmed row with its new attempt status, or insert one."""
    existing = _find_unconfirmed(connection, enrollment_id, reference)
    if existing is not None:
        if status == "declined":
            connection.execute(
                "UPDATE payments SET status = 'declined', created_at = ? WHERE id = ?",
                (now, existing["id"]),
            )
        return existing["id"]
    return _insert_payment(
        connection, enrollment_id, amount, method, status, reference, None, now
    )


def _insert_payment(connection, enrollment_id, amount, method, status, reference, staff_id, now):
    """Insert one payment row and return its id."""
    cursor = connection.execute(
        """
        INSERT INTO payments
            (enrollment_id, amount, method, status, reference, staff_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (enrollment_id, amount, method, status, reference, staff_id, now),
    )
    return cursor.lastrowid


def _insert_receipt(connection, payment_id, now):
    """Insert a unique receipt row tied to this payment and return (id, number)."""
    number = f"AH-{now[:4]}-{payment_id:06d}"
    token = secrets.token_hex(16)
    cursor = connection.execute(
        """
        INSERT INTO receipts (payment_id, number, token, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (payment_id, number, token, now),
    )
    return cursor.lastrowid, number


def _notify_attempt(enrollment, method, status):
    """Send a student notice after a declined or unconfirmed attempt commits."""
    if status == "declined":
        text = (
            f"Your {method} payment for {enrollment['course_name']} was declined. "
            "Your seat hold stays active until it expires, so you can retry or pay cash."
        )
    else:
        text = (
            f"Your {method} payment for {enrollment['course_name']} is unconfirmed. "
            "Your seat hold is paused from auto-expiry while the payment is checked."
        )
    notify(enrollment["student_id"], text)

def list_pending_academy_enrollments(academy_id):
    """Return payable pending enrollments for one academy (read-only)."""
    _require_positive_id(academy_id, "academy")
    now = datetime.datetime.strptime(current_time(), TIME_FORMAT)
    cutoff = (now - datetime.timedelta(hours=HOLD_HOURS)).strftime(TIME_FORMAT)
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT enrollments.id AS enrollment_id,
                   users.name AS student_name,
                   users.mobile AS student_mobile,
                   courses.name AS course_name,
                   courses.fee,
                   batches.name AS batch_name,
                   batches.days,
                   batches.start_time,
                   batches.end_time,
                   enrollments.created_at,
                   COALESCE(
                       (
                           SELECT p.status
                           FROM payments p
                           WHERE p.enrollment_id = enrollments.id
                           ORDER BY CASE p.status
                               WHEN 'paid' THEN 1
                               WHEN 'unconfirmed' THEN 2
                               WHEN 'declined' THEN 3
                               ELSE 4
                           END, p.id DESC
                           LIMIT 1
                       ),
                       'none'
                   ) AS payment_status
            FROM enrollments
            JOIN users ON users.id = enrollments.student_id
            JOIN batches ON batches.id = enrollments.batch_id
            JOIN courses ON courses.id = batches.course_id
            WHERE courses.academy_id = ?
              AND enrollments.status = 'pending'
              AND (
                  enrollments.created_at >= ?
                  OR EXISTS (
                      SELECT 1
                      FROM payments p2
                      WHERE p2.enrollment_id = enrollments.id
                        AND p2.status = 'unconfirmed'
                  )
              )
            ORDER BY enrollments.id DESC
            """,
            (academy_id, cutoff),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def get_enrollment_fee_for_academy(enrollment_id, academy_id):
    """Return course fee for an enrollment, blocking cross-academy staff access."""
    _require_positive_id(enrollment_id, "enrollment")
    _require_positive_id(academy_id, "academy")
    connection = get_connection()
    try:
        enrollment = _load_enrollment(connection, enrollment_id)
    finally:
        connection.close()
    if enrollment["academy_id"] != academy_id:
        raise NotAllowedError(
            "This enrollment belongs to a different academy.",
            logged_in=True,
        )
    return enrollment["fee"]


def list_open_academy_batches(academy_id):
    """Return open batches with free seat counts for an approved academy."""
    _require_positive_id(academy_id, "academy")
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT batches.id, batches.name AS batch_name, batches.days,
                   batches.start_time, batches.end_time,
                   courses.name AS course_name, courses.fee
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            WHERE academies.id = ?
              AND academies.status = 'approved'
              AND courses.available = 1
              AND batches.closed = 0
            ORDER BY courses.name, batches.name
            """,
            (academy_id,),
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["seats_left"] = seats_left(connection, row["id"])
            result.append(item)
        return result
    finally:
        connection.close()


def get_open_academy_batch(batch_id, academy_id):
    """Validate that a batch belongs to this academy and can accept a walk-in."""
    _require_positive_id(batch_id, "batch")
    _require_positive_id(academy_id, "academy")
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT batches.id, batches.closed, courses.fee, courses.available,
                   academies.id AS academy_id, academies.status AS academy_status
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            WHERE batches.id = ?
            """,
            (batch_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError("This batch was not found. Choose an open batch.")
        if row["academy_id"] != academy_id:
            raise NotAllowedError(
                "This batch belongs to a different academy.",
                logged_in=True,
            )
        if row["academy_status"] != "approved":
            raise ValidationError("This academy is not currently accepting enrollments.")
        if row["available"] != 1:
            raise ValidationError("This course is no longer available for enrollment.")
        if row["closed"] != 0:
            raise ValidationError("This batch is closed for new enrollments.")
        if seats_left(connection, batch_id) <= 0:
            raise ValidationError("This batch has no free seats left.")
        return dict(row)
    finally:
        connection.close()


def find_students_by_mobile(mobile):
    """Return active students sharing a normalized Pakistani mobile number."""
    ok, clean_mobile = check_mobile(mobile)
    if not ok:
        raise ValidationError(clean_mobile)
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT id, name, mobile, level
            FROM users
            WHERE role = 'student' AND status = 'active' AND mobile = ?
            ORDER BY name, id
            """,
            (clean_mobile,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def create_walkin_enrollment(name, mobile, level, batch_id, student_id=None):
    """Enroll an existing student or create a new walk-in student after checking seats."""
    _require_positive_id(batch_id, "batch")
    _check_batch_has_seat(batch_id)
    if student_id is not None:
        _require_positive_id(student_id, "student")
        _check_existing_student(student_id)
        return create_enrollment(student_id, batch_id)
    ok_name, name_msg = check_name(name)
    if not ok_name:
        raise ValidationError(name_msg)
    ok_mobile, mobile_or_msg = check_mobile(mobile)
    if not ok_mobile:
        raise ValidationError(mobile_or_msg)
    clean_level = str(level or "").strip()
    if clean_level not in LEVELS:
        joined = ", ".join(LEVELS)
        raise ValidationError(f"Choose a class level: {joined}.")
    new_student_id = create_user(
        str(name).strip(), None, mobile_or_msg, None, "student", clean_level
    )
    return create_enrollment(new_student_id, batch_id)


def _check_batch_has_seat(batch_id):
    """Confirm the batch is open and has at least one free seat before creating a user."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT batches.closed, courses.available, academies.status AS academy_status
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            WHERE batches.id = ?
            """,
            (batch_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError("This batch was not found. Choose an open batch.")
        if row["academy_status"] != "approved":
            raise ValidationError("This academy is not currently accepting enrollments.")
        if row["available"] != 1:
            raise ValidationError("This course is no longer available for enrollment.")
        if row["closed"] != 0:
            raise ValidationError("This batch is closed for new enrollments.")
        if seats_left(connection, batch_id) <= 0:
            raise ValidationError("This batch has no free seats left.")
    finally:
        connection.close()


def _check_existing_student(student_id):
    """Confirm a chosen walk-in student exists and is an active student account."""
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT role, status FROM users WHERE id = ?",
            (student_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NotFoundError("The selected student account was not found.")
    if row["role"] != "student" or row["status"] != "active":
        raise ValidationError("Choose an active student account for walk-in enrollment.")


def get_student_receipt_map(student_id):
    """Return {enrollment_id: {'id': receipt_id, 'number': number}} for a student."""
    _require_positive_id(student_id, "student")
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT payments.enrollment_id, receipts.id, receipts.number
            FROM receipts
            JOIN payments ON payments.id = receipts.payment_id
            JOIN enrollments ON enrollments.id = payments.enrollment_id
            WHERE enrollments.student_id = ?
            """,
            (student_id,),
        ).fetchall()
        return {
            row["enrollment_id"]: {"id": row["id"], "number": row["number"]}
            for row in rows
        }
    finally:
        connection.close()