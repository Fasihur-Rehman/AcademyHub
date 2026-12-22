"""Enrollment and payment reports for one academy and a date range."""

import datetime

from app.database import get_connection
from app.errors import ValidationError

ONLINE_METHODS = ("jazzcash", "easypaisa", "bank")
STATUSES = ("pending", "active", "cancelled")


def _check_dates(start, end):
    """Raise ValidationError unless both dates are real and in order."""
    try:
        first = datetime.datetime.strptime(str(start).strip(), "%Y-%m-%d")
        last = datetime.datetime.strptime(str(end).strip(), "%Y-%m-%d")
    except ValueError:
        raise ValidationError("Enter both dates as YYYY-MM-DD, such as 2026-01-31.") from None
    if last < first:
        raise ValidationError("The end date cannot be before the start date.")


def _check_filters(connection, academy_id, course_id, batch_id):
    """Raise ValidationError if the course or batch is not this academy's."""
    if course_id is not None and connection.execute(
        "SELECT id FROM courses WHERE id = ? AND academy_id = ?", (course_id, academy_id)
    ).fetchone() is None:
        raise ValidationError("Choose a course from your own academy.")
    if batch_id is not None and connection.execute(
        "SELECT batches.id FROM batches JOIN courses ON courses.id = batches.course_id "
        "WHERE batches.id = ? AND courses.academy_id = ?", (batch_id, academy_id)
    ).fetchone() is None:
        raise ValidationError("Choose a batch from your own academy.")


def _filter_sql(course_id, batch_id):
    """Return the extra WHERE text and values for the optional filters."""
    clause, values = "", []
    if course_id is not None:
        clause += " AND courses.id = ?"
        values.append(course_id)
    if batch_id is not None:
        clause += " AND batches.id = ?"
        values.append(batch_id)
    return clause, values


def _rows(connection, sql, academy_id, start, end, course_id, batch_id):
    """Run a report query with the academy, date range and filters."""
    clause, values = _filter_sql(course_id, batch_id)
    return [dict(row) for row in connection.execute(
        sql.format(extra=clause), [academy_id, start.strip(), end.strip()] + values).fetchall()]


def _run(academy_id, start, end, course_id, batch_id, sql):
    """Validate the request, then return the matching rows."""
    _check_dates(start, end)
    connection = get_connection()
    try:
        _check_filters(connection, academy_id, course_id, batch_id)
        return _rows(connection, sql, academy_id, start, end, course_id, batch_id)
    finally:
        connection.close()


ENROLLMENT_SQL = """
    SELECT users.name AS student, courses.name AS course, batches.name AS batch,
           enrollments.status, enrollments.created_at
    FROM enrollments
    JOIN users ON users.id = enrollments.student_id
    JOIN batches ON batches.id = enrollments.batch_id
    JOIN courses ON courses.id = batches.course_id
    WHERE courses.academy_id = ? AND substr(enrollments.created_at, 1, 10) BETWEEN ? AND ?{extra}
    ORDER BY enrollments.created_at
"""
PAYMENT_SQL = """
    SELECT users.name AS student, courses.name AS course, batches.name AS batch,
           payments.method, payments.amount, payments.created_at
    FROM payments
    JOIN enrollments ON enrollments.id = payments.enrollment_id
    JOIN users ON users.id = enrollments.student_id
    JOIN batches ON batches.id = enrollments.batch_id
    JOIN courses ON courses.id = batches.course_id
    WHERE courses.academy_id = ? AND payments.status = 'paid'
      AND substr(payments.created_at, 1, 10) BETWEEN ? AND ?{extra}
    ORDER BY payments.created_at
"""
REFUND_SQL = """
    SELECT users.name AS student, courses.name AS course, batches.name AS batch,
           (SELECT COALESCE(SUM(amount), 0) FROM payments
            WHERE enrollment_id = enrollments.id AND status = 'paid') AS amount,
           refunds.created_at
    FROM refunds
    JOIN enrollments ON enrollments.id = refunds.enrollment_id
    JOIN users ON users.id = enrollments.student_id
    JOIN batches ON batches.id = enrollments.batch_id
    JOIN courses ON courses.id = batches.course_id
    WHERE courses.academy_id = ? AND refunds.status = 'refunded'
      AND substr(refunds.created_at, 1, 10) BETWEEN ? AND ?{extra}
    ORDER BY refunds.created_at
"""


def enrollment_report(academy_id, start_date, end_date, course_id=None, batch_id=None):
    """Return counts by status and one row per enrollment in the range."""
    rows = _run(academy_id, start_date, end_date, course_id, batch_id, ENROLLMENT_SQL)
    counts = {status: sum(1 for row in rows if row["status"] == status) for status in STATUSES}
    return {"counts": counts, "rows": rows, "total": len(rows)}


def payment_report(academy_id, start_date, end_date, course_id=None, batch_id=None):
    """Return online, cash, refund and net totals with the transactions."""
    payments = _run(academy_id, start_date, end_date, course_id, batch_id, PAYMENT_SQL)
    refunds = _run(academy_id, start_date, end_date, course_id, batch_id, REFUND_SQL)
    online = sum(row["amount"] for row in payments if row["method"] in ONLINE_METHODS)
    cash = sum(row["amount"] for row in payments if row["method"] == "cash")
    refunded = sum(row["amount"] for row in refunds)
    return {"online_total": online, "cash_total": cash, "refund_total": refunded,
            "net": online + cash - refunded, "payments": payments, "refunds": refunds,
            "total": len(payments) + len(refunds)}
