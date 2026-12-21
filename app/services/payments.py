"""Payment recording, receipts, and failed or unconfirmed online attempts."""

import secrets

from app.database import get_connection, log_action
from app.errors import NotFoundError, ValidationError
from app.services.enrollment import expire_old_holds
from app.services.notifications import notify
from app.utils import current_time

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
        payment_id = _insert_payment(
            connection, enrollment_id, amount, clean_method, "paid", clean_ref, staff_id, now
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
        payment_id = _insert_payment(
            connection, enrollment_id, amount, clean_method, status, clean_ref, None, now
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
    token = secrets.token_urlsafe(32)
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