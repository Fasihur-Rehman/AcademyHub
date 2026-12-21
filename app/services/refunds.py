"""Enrollment cancellation and refund decisions (UC-13, UC-19, UC-20)."""

from app.database import get_connection, log_action
from app.errors import NotAllowedError, NotFoundError, ValidationError
from app.services.gateway import send_refund_to_gateway
from app.services.notifications import notify
from app.utils import current_time

MAX_REASON_LENGTH = 500


def cancel_enrollment(student_id, enrollment_id, reason=""):
    """Cancel a student's own enrollment; paid ones create a pending refund row."""
    _require_positive_id(student_id, "student")
    _require_positive_id(enrollment_id, "enrollment")
    clean_reason = _clean_reason(reason, required=False)
    connection = get_connection()
    committed = False
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = _load_enrollment(connection, enrollment_id)
        if row["student_id"] != student_id:
            raise NotAllowedError(
                "You can only cancel your own enrollments.",
                logged_in=True,
            )
        if row["status"] == "cancelled":
            raise ValidationError("This enrollment is already cancelled.")
        paid = _has_paid_payment(connection, enrollment_id)
        if paid and not clean_reason:
            raise ValidationError(
                "Enter a reason (up to 500 characters) to cancel a paid enrollment."
            )
        final_reason = clean_reason or "Cancelled by student."
        refund_id = _apply_cancel(connection, enrollment_id, final_reason, paid, student_id)
        connection.commit()
        committed = True
    finally:
        if not committed and connection.in_transaction:
            connection.rollback()
        connection.close()
    _notify_cancel(row, refund_id, by_academy=False)
    return {"enrollment_id": enrollment_id, "refund_id": refund_id}


def academy_cancel_enrollment(academy_id, actor_id, enrollment_id, reason):
    """Cancel an enrollment belonging to this academy and queue a refund if paid."""
    _require_positive_id(academy_id, "academy")
    _require_positive_id(actor_id, "staff account")
    _require_positive_id(enrollment_id, "enrollment")
    clean_reason = _clean_reason(reason, required=True)
    connection = get_connection()
    committed = False
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = _load_enrollment(connection, enrollment_id)
        if row["academy_id"] != academy_id:
            raise NotAllowedError(
                "This enrollment belongs to a different academy.",
                logged_in=True,
            )
        if row["status"] == "cancelled":
            raise ValidationError("This enrollment is already cancelled.")
        paid = _has_paid_payment(connection, enrollment_id)
        refund_id = _apply_cancel(connection, enrollment_id, clean_reason, paid, actor_id)
        connection.commit()
        committed = True
    finally:
        if not committed and connection.in_transaction:
            connection.rollback()
        connection.close()
    _notify_cancel(row, refund_id, by_academy=True)
    return {"enrollment_id": enrollment_id, "refund_id": refund_id}


def list_academy_refunds(academy_id):
    """Return all refund requests for one academy, newest first."""
    _require_positive_id(academy_id, "academy")
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT refunds.id, refunds.enrollment_id, refunds.reason,
                   refunds.status, refunds.decision_reason, refunds.created_at,
                   users.name AS student_name, users.mobile AS student_mobile,
                   courses.name AS course_name, batches.name AS batch_name,
                   payments.amount, payments.method, payments.reference
            FROM refunds
            JOIN enrollments ON enrollments.id = refunds.enrollment_id
            JOIN users ON users.id = enrollments.student_id
            JOIN batches ON batches.id = enrollments.batch_id
            JOIN courses ON courses.id = batches.course_id
            LEFT JOIN payments
                ON payments.enrollment_id = enrollments.id AND payments.status = 'paid'
            WHERE courses.academy_id = ?
            ORDER BY refunds.id DESC
            """,
            (academy_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


async def decide_refund(refund_id, academy_id, approve, reason="", actor_id=None, outcome="refunded"):
    """Approve or reject a refund request, calling the mock gateway for online fees."""
    _require_positive_id(refund_id, "refund")
    _require_positive_id(academy_id, "academy")
    clean_reason = _clean_reason(reason, required=not approve)
    refund = _load_refund_for_academy(refund_id, academy_id)
    if refund["status"] == "refunded":
        raise ValidationError("This refund has already been completed.")
    if refund["status"] == "rejected":
        raise ValidationError("This refund has already been rejected.")
    if not approve:
        return _save_refund_decision(refund, "rejected", clean_reason, actor_id)
    new_status = await _process_approved_refund(refund, outcome)
    return _save_refund_decision(refund, new_status, clean_reason, actor_id)


async def _process_approved_refund(refund, outcome):
    """Mark cash refunded directly, or ask the mock gateway for online payments."""
    method = refund["method"]
    if method == "cash" or method is None:
        return "refunded"
    reference = refund["reference"] or f"REF-{refund['id']}"
    try:
        return await send_refund_to_gateway(
            refund["amount"] or 0, method, reference, outcome=outcome
        )
    except ConnectionError:
        return "approved_pending"


def _save_refund_decision(refund, new_status, decision_reason, actor_id):
    """Persist the refund status and audit log row, then notify the student."""
    connection = get_connection()
    committed = False
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE refunds SET status = ?, decision_reason = ? WHERE id = ?",
            (new_status, decision_reason or None, refund["id"]),
        )
        log_action(
            connection,
            actor_id,
            "refund_decision",
            f"Refund #{refund['id']} for enrollment #{refund['enrollment_id']} marked {new_status}",
        )
        connection.commit()
        committed = True
    finally:
        if not committed and connection.in_transaction:
            connection.rollback()
        connection.close()
    _notify_refund(refund, new_status, decision_reason)
    return {"id": refund["id"], "status": new_status, "decision_reason": decision_reason}


def _load_refund_for_academy(refund_id, academy_id):
    """Load one refund row joined to payment and course details, checking academy scope."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT refunds.id, refunds.enrollment_id, refunds.status,
                   enrollments.student_id, courses.academy_id, courses.name AS course_name,
                   payments.amount, payments.method, payments.reference
            FROM refunds
            JOIN enrollments ON enrollments.id = refunds.enrollment_id
            JOIN batches ON batches.id = enrollments.batch_id
            JOIN courses ON courses.id = batches.course_id
            LEFT JOIN payments
                ON payments.enrollment_id = enrollments.id AND payments.status = 'paid'
            WHERE refunds.id = ?
            """,
            (refund_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NotFoundError("This refund request was not found.")
    if row["academy_id"] != academy_id:
        raise NotAllowedError(
            "This refund belongs to a different academy.",
            logged_in=True,
        )
    return dict(row)


def _apply_cancel(connection, enrollment_id, cancel_reason, paid, actor_id):
    """Cancel the enrollment, insert a pending refund if paid, and log the action."""
    connection.execute(
        "UPDATE enrollments SET status = 'cancelled', cancel_reason = ? WHERE id = ?",
        (cancel_reason, enrollment_id),
    )
    refund_id = None
    if paid:
        existing = connection.execute(
            "SELECT id FROM refunds WHERE enrollment_id = ?",
            (enrollment_id,),
        ).fetchone()
        if existing is not None:
            refund_id = existing["id"]
        else:
            cursor = connection.execute(
                """
                INSERT INTO refunds (enrollment_id, reason, status, created_at)
                VALUES (?, ?, 'pending', ?)
                """,
                (enrollment_id, cancel_reason, current_time()),
            )
            refund_id = cursor.lastrowid
    log_action(
        connection,
        actor_id,
        "cancel_enrollment",
        f"Enrollment #{enrollment_id} cancelled: {cancel_reason}",
    )
    return refund_id


def _load_enrollment(connection, enrollment_id):
    """Fetch an enrollment with course and academy details for cancellation checks."""
    row = connection.execute(
        """
        SELECT enrollments.id, enrollments.student_id, enrollments.status,
               courses.academy_id, courses.name AS course_name,
               batches.name AS batch_name
        FROM enrollments
        JOIN batches ON batches.id = enrollments.batch_id
        JOIN courses ON courses.id = batches.course_id
        WHERE enrollments.id = ?
        """,
        (enrollment_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("This enrollment was not found.")
    return row


def _has_paid_payment(connection, enrollment_id):
    """Return True when this enrollment has a paid payment record."""
    row = connection.execute(
        "SELECT 1 FROM payments WHERE enrollment_id = ? AND status = 'paid'",
        (enrollment_id,),
    ).fetchone()
    return row is not None


def _notify_cancel(row, refund_id, by_academy):
    """Tell the student that their enrollment was cancelled and whether a refund was queued."""
    who = "by the academy" if by_academy else "at your request"
    text = (
        f"Your enrollment in {row['course_name']} ({row['batch_name']}) "
        f"was cancelled {who}."
    )
    if refund_id is not None:
        text += f" Refund request #{refund_id} is now pending review."
    notify(row["student_id"], text)


def _notify_refund(refund, status, reason):
    """Tell the student the latest outcome of their refund request."""
    text = f"Refund #{refund['id']} for {refund['course_name']} is now {status}."
    if reason:
        text += f" Note: {reason}"
    notify(refund["student_id"], text)


def _clean_reason(reason, required):
    """Trim a reason string and enforce the 500-character limit."""
    clean = str(reason or "").strip()
    if required and not clean:
        raise ValidationError("Enter a reason (up to 500 characters).")
    if len(clean) > MAX_REASON_LENGTH:
        raise ValidationError(f"Keep the reason within {MAX_REASON_LENGTH} characters.")
    return clean


def _require_positive_id(value, label):
    """Reject missing or non-positive integer ids."""
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValidationError(f"Choose a valid {label} id.")
