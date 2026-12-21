"""Enrollment rules: 24-hour hold expiry and seat reservation."""

import datetime

from app.database import get_connection
from app.errors import NotAllowedError, NotFoundError, ValidationError
from app.services.catalog import seats_left
from app.services.notifications import notify
from app.utils import current_time, times_overlap

HOLD_HOURS = 24
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
EXPIRED_REASON = "Hold expired after 24 hours without payment."


def expire_old_holds(connection):
    """Cancel pending holds older than 24 hours without an unconfirmed payment.

    The caller owns the transaction and commits after calling this function.
    """
    now = datetime.datetime.strptime(current_time(), TIME_FORMAT)
    cutoff = (now - datetime.timedelta(hours=HOLD_HOURS)).strftime(TIME_FORMAT)
    cursor = connection.execute(
        """
        UPDATE enrollments
        SET status = 'cancelled', cancel_reason = ?
        WHERE status = 'pending'
          AND created_at < ?
          AND NOT EXISTS (
              SELECT 1
              FROM payments
              WHERE payments.enrollment_id = enrollments.id
                AND payments.status = 'unconfirmed'
          )
        """,
        (EXPIRED_REASON, cutoff),
    )
    return cursor.rowcount


def create_enrollment(student_id, batch_id):
    """Hold one seat for 24 hours in one transaction and notify after commit."""
    _require_positive_id(student_id, "student")
    _require_positive_id(batch_id, "batch")
    connection = get_connection()
    committed = False
    try:
        connection.execute("BEGIN IMMEDIATE")
        expire_old_holds(connection)
        _check_student(connection, student_id)
        batch = _load_open_batch(connection, batch_id)
        _check_conflicts(connection, student_id, batch)
        if seats_left(connection, batch_id) <= 0:
            raise ValidationError("This batch has no free seats left. Choose another batch.")
        enrollment_id = _insert_pending_enrollment(connection, student_id, batch_id)
        connection.commit()
        committed = True
    finally:
        if not committed and connection.in_transaction:
            connection.rollback()
        connection.close()
    notify(
        student_id,
        f"Seat held for 24 hours in {batch['course_name']} ({batch['batch_name']}) "
        f"at {batch['academy_name']}. Complete payment to confirm.",
    )
    return enrollment_id


def _require_positive_id(value, label):
    """Reject missing or non-positive integer ids before opening the database."""
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValidationError(f"Choose a valid {label} before enrolling.")


def _check_student(connection, student_id):
    """Confirm the account exists, has the student role, and is active."""
    student = connection.execute(
        "SELECT role, status FROM users WHERE id = ?",
        (student_id,),
    ).fetchone()
    if student is None:
        raise NotFoundError("This student account was not found. Log in and try again.")
    if student["role"] != "student":
        raise ValidationError("Only student accounts can enroll in a batch.")
    if student["status"] != "active":
        raise ValidationError("This student account is not active and cannot enroll.")


def _load_open_batch(connection, batch_id):
    """Load batch, course, and academy details, verifying all are open."""
    batch = connection.execute(
        """
        SELECT batches.id, batches.name AS batch_name, batches.days,
               batches.start_time, batches.end_time, batches.closed,
               courses.name AS course_name, courses.available,
               academies.name AS academy_name, academies.status AS academy_status
        FROM batches
        JOIN courses ON courses.id = batches.course_id
        JOIN academies ON academies.id = courses.academy_id
        WHERE batches.id = ?
        """,
        (batch_id,),
    ).fetchone()
    if batch is None:
        raise NotFoundError("This batch was not found. Go back and choose another batch.")
    if batch["academy_status"] != "approved":
        raise ValidationError("This academy is not currently accepting enrollments.")
    if batch["available"] != 1:
        raise ValidationError("This course is no longer available for enrollment.")
    if batch["closed"] != 0:
        raise ValidationError("This batch is closed for new enrollments. Choose another batch.")
    return batch


def _check_conflicts(connection, student_id, batch):
    """Reject duplicate batch enrollments and timetable clashes."""
    existing = connection.execute(
        """
        SELECT enrollments.batch_id, batches.name AS batch_name,
               batches.days, batches.start_time, batches.end_time,
               courses.name AS course_name
        FROM enrollments
        JOIN batches ON batches.id = enrollments.batch_id
        JOIN courses ON courses.id = batches.course_id
        WHERE enrollments.student_id = ?
          AND enrollments.status IN ('pending', 'active')
        """,
        (student_id,),
    ).fetchall()
    for row in existing:
        if row["batch_id"] == batch["id"]:
            raise ValidationError(
                "You already have a pending or active enrollment in this batch."
            )
        if times_overlap(
            batch["days"], batch["start_time"], batch["end_time"],
            row["days"], row["start_time"], row["end_time"],
        ):
            raise ValidationError(
                f"This batch clashes with {row['course_name']} "
                f"({row['batch_name']}, {row['days']} {row['start_time']}-{row['end_time']})."
            )


def _insert_pending_enrollment(connection, student_id, batch_id):
    """Insert a new pending enrollment and return its id."""
    cursor = connection.execute(
        """
        INSERT INTO enrollments (student_id, batch_id, status, created_at)
        VALUES (?, ?, 'pending', ?)
        """,
        (student_id, batch_id, current_time()),
    )
    return cursor.lastrowid

def get_batch_for_confirm(batch_id):
    """Load batch, course, academy, teacher, and free seats for the confirm page."""
    _require_positive_id(batch_id, "batch")
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT batches.id, batches.name AS batch_name, batches.days,
                   batches.start_time, batches.end_time, batches.start_date,
                   batches.end_date, batches.closed, courses.name AS course_name,
                   courses.fee, courses.available, academies.name AS academy_name,
                   academies.status AS academy_status, users.name AS teacher_name
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            JOIN users ON users.id = batches.teacher_id
            WHERE batches.id = ?
            """,
            (batch_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError("This batch was not found. Choose another batch.")
        data = dict(row)
        data["seats_left"] = seats_left(connection, batch_id)
        return data
    finally:
        connection.close()


def get_student_hold(student_id, enrollment_id, batch_id):
    """Return a student's own enrollment row for this batch, or None."""
    if not isinstance(enrollment_id, int) or enrollment_id <= 0:
        return None
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT id, status, created_at
            FROM enrollments
            WHERE id = ? AND student_id = ? AND batch_id = ?
            """,
            (enrollment_id, student_id, batch_id),
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        connection.close()


PAYMENT_STATUS_SQL = """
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
    )
"""


def list_student_enrollments(student_id):
    """Return a student's enrollments with schedule, fee, and payment status."""
    if student_id is None:
        return []
    connection = get_connection()
    try:
        rows = connection.execute(
            f"""
            SELECT enrollments.id AS enrollment_id,
                   enrollments.status,
                   {PAYMENT_STATUS_SQL} AS payment_status,
                   enrollments.created_at,
                   batches.id AS batch_id,
                   batches.name AS batch_name,
                   batches.days,
                   batches.start_time,
                   batches.end_time,
                   courses.name AS course_name,
                   academies.name AS academy_name,
                   teachers.name AS teacher_name,
                   courses.fee
            FROM enrollments
            JOIN batches ON batches.id = enrollments.batch_id
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            JOIN users AS teachers ON teachers.id = batches.teacher_id
            WHERE enrollments.student_id = ?
            ORDER BY enrollments.id DESC
            """,
            (student_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def list_batch_students(batch_id):
    """Return pending and active students enrolled in one batch."""
    if batch_id is None:
        return []
    connection = get_connection()
    try:
        rows = connection.execute(
            f"""
            SELECT enrollments.id AS enrollment_id,
                   users.id AS student_id,
                   users.name,
                   users.mobile,
                   enrollments.status,
                   {PAYMENT_STATUS_SQL} AS payment_status
            FROM enrollments
            JOIN users ON users.id = enrollments.student_id
            WHERE enrollments.batch_id = ?
              AND enrollments.status IN ('pending', 'active')
            ORDER BY CASE enrollments.status
                WHEN 'active' THEN 1
                ELSE 2
            END, users.name, enrollments.id
            """,
            (batch_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()

VALID_ENROLLMENT_STATUSES = ("pending", "active", "cancelled")


def list_academy_enrollments(academy_id, search="", course_id=None, batch_id=None, status=""):
    """Search and filter enrollments belonging to one academy."""
    _require_positive_id(academy_id, "academy")
    clauses = ["courses.academy_id = ?"]
    params = [academy_id]
    text = str(search or "").strip()
    if text:
        like = f"%{text}%"
        clauses.append("(users.name LIKE ? OR COALESCE(users.mobile, '') LIKE ?)")
        params.extend([like, like])
    if course_id is not None:
        clauses.append("courses.id = ?")
        params.append(course_id)
    if batch_id is not None:
        clauses.append("batches.id = ?")
        params.append(batch_id)
    clean_status = str(status or "").strip()
    if clean_status in VALID_ENROLLMENT_STATUSES:
        clauses.append("enrollments.status = ?")
        params.append(clean_status)
    where_sql = " AND ".join(clauses)
    connection = get_connection()
    try:
        rows = connection.execute(
            f"""
            SELECT enrollments.id AS enrollment_id,
                   enrollments.status,
                   {PAYMENT_STATUS_SQL} AS payment_status,
                   enrollments.created_at,
                   users.name AS student_name,
                   users.mobile AS student_mobile,
                   courses.id AS course_id,
                   courses.name AS course_name,
                   courses.fee,
                   batches.id AS batch_id,
                   batches.name AS batch_name
            FROM enrollments
            JOIN users ON users.id = enrollments.student_id
            JOIN batches ON batches.id = enrollments.batch_id
            JOIN courses ON courses.id = batches.course_id
            WHERE {where_sql}
            ORDER BY enrollments.id DESC
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def list_academy_filter_options(academy_id):
    """Return courses and batches for the academy enrollments filter form."""
    _require_positive_id(academy_id, "academy")
    connection = get_connection()
    try:
        courses = connection.execute(
            "SELECT id, name FROM courses WHERE academy_id = ? ORDER BY name",
            (academy_id,),
        ).fetchall()
        batches = connection.execute(
            """
            SELECT batches.id, batches.name, courses.name AS course_name
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            WHERE courses.academy_id = ?
            ORDER BY courses.name, batches.name
            """,
            (academy_id,),
        ).fetchall()
        return {
            "courses": [dict(row) for row in courses],
            "batches": [dict(row) for row in batches],
        }
    finally:
        connection.close()


def get_academy_enrollment_detail(enrollment_id, academy_id):
    """Return one enrollment detail row after checking it belongs to this academy."""
    _require_positive_id(enrollment_id, "enrollment")
    _require_positive_id(academy_id, "academy")
    connection = get_connection()
    try:
        row = connection.execute(
            f"""
            SELECT enrollments.id AS enrollment_id,
                   enrollments.status,
                   enrollments.created_at,
                   enrollments.cancel_reason,
                   {PAYMENT_STATUS_SQL} AS payment_status,
                   users.name AS student_name,
                   users.mobile AS student_mobile,
                   courses.academy_id,
                   courses.name AS course_name,
                   courses.fee,
                   batches.name AS batch_name,
                   batches.days,
                   batches.start_time,
                   batches.end_time,
                   refunds.status AS refund_status
            FROM enrollments
            JOIN users ON users.id = enrollments.student_id
            JOIN batches ON batches.id = enrollments.batch_id
            JOIN courses ON courses.id = batches.course_id
            LEFT JOIN refunds ON refunds.enrollment_id = enrollments.id
            WHERE enrollments.id = ?
            """,
            (enrollment_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NotFoundError("This enrollment was not found.")
    if row["academy_id"] != academy_id:
        raise NotAllowedError(
            "This enrollment belongs to a different academy.",
            logged_in=True,
        )
    return dict(row)


def get_student_enrollment_detail(enrollment_id, student_id):
    """Return one enrollment owned by the student for the cancel confirmation page."""
    _require_positive_id(enrollment_id, "enrollment")
    _require_positive_id(student_id, "student")
    for row in list_student_enrollments(student_id):
        if row["enrollment_id"] == enrollment_id:
            return row
    raise NotFoundError("This enrollment was not found on your account.")
