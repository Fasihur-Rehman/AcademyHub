"""Talk to the mock payment gateway with a 60 second limit."""

import asyncio
import datetime
import logging
import os
import secrets
import sqlite3
import time

import requests

from app.database import get_connection
from app.errors import NotFoundError, ValidationError
from app.services.enrollment import list_student_enrollments
from app.services.payments import record_payment, save_payment_attempt

logger = logging.getLogger(__name__)
ONLINE_METHODS = ("jazzcash", "easypaisa", "bank")
TIMEOUT_SECONDS = float(os.environ.get("ACADEMYHUB_GATEWAY_TIMEOUT", "60"))
SLOW_SECONDS = float(os.environ.get("ACADEMYHUB_GATEWAY_SLOW", "70"))
UNCONFIRMED_HOURS = 24


def gateway_url(path):
    """Build the local mock address. Tests can set ACADEMYHUB_GATEWAY_URL."""
    base = os.environ.get("ACADEMYHUB_GATEWAY_URL", "http://127.0.0.1:8000")
    return base.rstrip("/") + path


async def send_to_gateway(amount, method, reference, outcome="paid"):
    """Ask the mock for paid, declined, or unconfirmed. Wait at most 60 seconds."""
    payload = _payload(amount, method, reference, outcome)
    try:
        body = await asyncio.wait_for(
            asyncio.to_thread(_post, "/mock-gateway/pay", payload),
            timeout=TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        return "unconfirmed"
    return _payment_status(body)


async def send_refund_to_gateway(amount, method, reference, outcome="refunded"):
    """Ask the mock for refunded or failed."""
    payload = _payload(amount, method, reference, outcome)
    try:
        body = await asyncio.wait_for(
            asyncio.to_thread(_post, "/mock-gateway/refund", payload),
            timeout=TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        return "failed"
    return _refund_status(body)


def mock_pay_result(amount, method, reference, outcome="paid"):
    """Return the mock payment answer after an optional delay."""
    _check_request(amount, method, reference)
    _maybe_delay(outcome)
    if outcome in ("declined", "unconfirmed"):
        return {"status": outcome}
    return {"status": "paid"}


def mock_refund_result(amount, method, reference, outcome="refunded"):
    """Return the mock refund answer after an optional delay."""
    _check_request(amount, method, reference)
    _maybe_delay(outcome)
    if outcome == "failed":
        return {"status": "failed"}
    return {"status": "refunded"}


def pending_payment(student_id, enrollment_id):
    """Return the student's pending enrollment, or raise."""
    for row in list_student_enrollments(student_id):
        if row["enrollment_id"] == enrollment_id:
            return _ready_to_pay(row)
    raise NotFoundError(
        "That enrollment was not found on your account. Open My courses and choose a pending class."
    )


async def take_online_payment(student_id, enrollment_id, method, outcome="paid"):
    """Call the gateway and store paid, declined, or unconfirmed."""
    row = pending_payment(student_id, enrollment_id)
    _check_method(method)
    reference = "AH-" + secrets.token_hex(8)
    try:
        status = await send_to_gateway(row["fee"], method, reference, outcome)
    except ConnectionError as error:
        raise ValidationError(str(error)) from error
    return _store_result(row, method, reference, status)


async def settle_unconfirmed_payments():
    """Ask again for payments that are still unconfirmed and under 24 hours old."""
    for row in _unconfirmed_rows():
        await _settle_one(row)


def _payload(amount, method, reference, outcome):
    """Build the JSON body for the mock."""
    return {
        "amount": amount,
        "method": method,
        "reference": reference,
        "outcome": outcome or "paid",
    }


def _post(path, payload):
    """Send one HTTP request on a worker thread."""
    try:
        response = requests.post(gateway_url(path), json=payload, timeout=TIMEOUT_SECONDS + 5)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as error:
        raise ConnectionError(
            "The payment gateway could not be reached. Try again in a few minutes."
        ) from error


def _payment_status(body):
    """Read paid, declined, or unconfirmed from the mock."""
    status = (body or {}).get("status")
    if status not in ("paid", "declined", "unconfirmed"):
        raise ConnectionError("The payment gateway sent an answer this site does not understand.")
    return status


def _refund_status(body):
    """Read refunded or failed from the mock."""
    status = (body or {}).get("status")
    if status not in ("refunded", "failed"):
        raise ConnectionError("The refund gateway sent an answer this site does not understand.")
    return status


def _check_request(amount, method, reference):
    """Refuse a mock call that is missing the shared fields."""
    if amount is None or int(amount) < 0:
        raise ValidationError("Enter a fee amount in whole rupees.")
    _check_method(method)
    if not reference:
        raise ValidationError("A payment needs a reference.")


def _check_method(method):
    """Allow only the three online methods."""
    if method not in ONLINE_METHODS:
        joined = ", ".join(ONLINE_METHODS)
        raise ValidationError(f"Choose one online method: {joined}.")


def _maybe_delay(outcome):
    """Sleep when the tester asked for a slow gateway."""
    if outcome == "slow":
        time.sleep(SLOW_SECONDS)


def _ready_to_pay(row):
    """Refuse an enrollment that is not waiting for payment."""
    if row["status"] != "pending":
        raise ValidationError(
            "This enrollment is not waiting for an online payment. Open My courses and choose a pending class."
        )
    if row.get("payment_status") not in ("none", "declined", None):
        raise ValidationError(
            "This enrollment already has a payment in progress. Wait, or choose another class."
        )
    return row


def _store_result(row, method, reference, status):
    """Save a paid receipt or a declined/unconfirmed attempt."""
    enrollment_id = row["enrollment_id"]
    amount = row["fee"]
    if status == "paid":
        receipt_id = record_payment(enrollment_id, amount, method, reference=reference)
        return {"status": status, "receipt_id": receipt_id, "reference": reference}
    payment_id = save_payment_attempt(enrollment_id, amount, method, status, reference)
    return {"status": status, "payment_id": payment_id, "reference": reference}


def _unconfirmed_rows():
    """Load unconfirmed payments from the last 24 hours."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT enrollment_id, amount, method, reference, created_at
            FROM payments
            WHERE status = 'unconfirmed'
            """
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        connection.close()
    return [dict(row) for row in rows if _within_day(row["created_at"])]


def _within_day(created_at):
    """Return True when the payment is still inside the 24 hour window."""
    try:
        created = datetime.datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return False
    return datetime.datetime.now() - created <= datetime.timedelta(hours=UNCONFIRMED_HOURS)


async def _settle_one(row):
    """Turn one unconfirmed row into paid or declined when the mock answers."""
    try:
        status = await send_to_gateway(row["amount"], row["method"], row["reference"], "paid")
    except ConnectionError:
        logger.exception("An unconfirmed payment could not be checked.")
        return
    if status == "unconfirmed":
        return
    _store_result(
        {"enrollment_id": row["enrollment_id"], "fee": row["amount"]},
        row["method"],
        row["reference"],
        status,
    )
