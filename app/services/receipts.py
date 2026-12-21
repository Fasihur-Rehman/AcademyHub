"""Receipt lookups, QR code images, PDF downloads, and gate verification."""

import hmac
import io

import qrcode
from fpdf import FPDF

from app.database import get_connection
from app.errors import NotAllowedError, NotFoundError, ValidationError

MAX_TOKEN_LENGTH = 200

RECEIPT_SELECT = """
    SELECT receipts.id, receipts.payment_id, receipts.number,
           receipts.token, receipts.created_at,
           payments.amount, payments.method, payments.status AS payment_status,
           payments.reference, payments.created_at AS paid_at,
           enrollments.id AS enrollment_id, enrollments.student_id,
           enrollments.status AS enrollment_status,
           users.name AS student_name, users.mobile AS student_mobile,
           batches.id AS batch_id, batches.name AS batch_name,
           batches.days, batches.start_time, batches.end_time,
           batches.start_date, batches.end_date,
           courses.name AS course_name,
           academies.id AS academy_id, academies.name AS academy_name,
           academies.area AS academy_area, academies.city AS academy_city,
           academies.contact AS academy_contact
    FROM receipts
    JOIN payments ON payments.id = receipts.payment_id
    JOIN enrollments ON enrollments.id = payments.enrollment_id
    JOIN users ON users.id = enrollments.student_id
    JOIN batches ON batches.id = enrollments.batch_id
    JOIN courses ON courses.id = batches.course_id
    JOIN academies ON academies.id = courses.academy_id
"""


def get_receipt_details(receipt_id, viewer_id, viewer_role, academy_id=None):
    """Return one receipt if the viewer owns it or belongs to its academy."""
    _require_positive_id(receipt_id, "receipt")
    connection = get_connection()
    try:
        row = connection.execute(
            RECEIPT_SELECT + " WHERE receipts.id = ?",
            (receipt_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NotFoundError("This receipt was not found. Open your receipts list and try again.")
    if not _can_view_receipt(row, viewer_id, viewer_role, academy_id):
        raise NotAllowedError(
            "You do not have permission to view this receipt.",
            logged_in=True,
        )
    return dict(row)


def list_student_receipts(student_id):
    """Return all receipts belonging to one student, newest first."""
    _require_positive_id(student_id, "student")
    connection = get_connection()
    try:
        rows = connection.execute(
            RECEIPT_SELECT + " WHERE enrollments.student_id = ? ORDER BY receipts.id DESC",
            (student_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def list_academy_receipts(academy_id):
    """Return all receipts issued for one academy, newest first."""
    _require_positive_id(academy_id, "academy")
    connection = get_connection()
    try:
        rows = connection.execute(
            RECEIPT_SELECT + " WHERE academies.id = ? ORDER BY receipts.id DESC",
            (academy_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def make_qr_png(token):
    """Encode one receipt token into PNG bytes in memory."""
    clean = _clean_token(token)
    if clean is None:
        raise ValidationError("A receipt token is required to build its QR code.")
    qr = qrcode.QRCode(box_size=6, border=2)
    qr.add_data(clean)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def make_receipt_pdf(receipt):
    """Build a downloadable PDF receipt with the QR code embedded."""
    qr_bytes = make_qr_png(receipt["token"])
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "AcademyHub Payment Receipt", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    _add_pdf_details(pdf, receipt)
    pdf.ln(5)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "Gate Verification QR Code:", new_x="LMARGIN", new_y="NEXT")
    pdf.image(io.BytesIO(qr_bytes), w=45)
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 9)
    pdf.multi_cell(
        0,
        5,
        _safe_pdf_text(f"Token: {receipt['token']}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    return bytes(pdf.output())


def verify_token(token, academy_id=None):
    """Check a scanned or pasted token and return result status plus receipt details.

    Possible result values: Valid, Payment Pending, Cancelled, Invalid, Other Academy.
    """
    clean = _clean_token(token)
    if clean is None:
        return _verify_outcome("Invalid", "Enter or scan a receipt token.")
    connection = get_connection()
    try:
        row = connection.execute(
            RECEIPT_SELECT + " WHERE receipts.token = ?",
            (clean,),
        ).fetchone()
    finally:
        connection.close()
    if row is None or not hmac.compare_digest(row["token"], clean):
        return _verify_outcome("Invalid", "No receipt matched this QR code or token.")
    if academy_id is not None and row["academy_id"] != academy_id:
        return _verify_outcome("Other Academy", "This receipt belongs to a different academy.")
    if row["enrollment_status"] == "cancelled":
        return _verify_outcome("Cancelled", "This enrollment is no longer active.")
    if row["payment_status"] != "paid":
        return _verify_outcome("Payment Pending", "This payment is not marked as paid.")
    if row["enrollment_status"] != "active":
        return _verify_outcome("Cancelled", "This enrollment is no longer active.")
    return {"result": "Valid", "valid": True, "reason": "", "receipt": dict(row)}


def _verify_outcome(result_label, reason):
    """Build a non-valid verification dictionary without student details."""
    return {"result": result_label, "valid": False, "reason": reason, "receipt": None}


def _add_pdf_details(pdf, receipt):
    """Write receipt fields cleanly using a Latin-1 safe helper."""
    schedule = f"{receipt['days']}, {receipt['start_time']} - {receipt['end_time']}"
    rows = (
        ("Receipt No", receipt["number"]),
        ("Date", receipt["paid_at"]),
        ("Student", receipt["student_name"]),
        ("Academy", f"{receipt['academy_name']} ({receipt['academy_area']}, {receipt['academy_city']})"),
        ("Course", receipt["course_name"]),
        ("Batch", receipt["batch_name"]),
        ("Schedule", schedule),
        ("Amount", f"Rs. {receipt['amount']}"),
        ("Method", receipt["method"]),
        ("Reference", receipt["reference"] or "-"),
        ("Status", receipt["enrollment_status"]),
    )
    for label, value in rows:
        _add_pdf_row(pdf, label, value)


def _add_pdf_row(pdf, label, value):
    """Write one label-value line onto the receipt PDF."""
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(35, 7, f"{label}:")
    pdf.set_font("Helvetica", "", 11)
    pdf.multi_cell(0, 7, _safe_pdf_text(value), new_x="LMARGIN", new_y="NEXT")


def _can_view_receipt(row, viewer_id, viewer_role, academy_id):
    """Allow only the owning student or staff of the same academy."""
    if viewer_role == "student":
        return row["student_id"] == viewer_id
    if viewer_role in ("academy_admin", "front_desk"):
        return academy_id is not None and row["academy_id"] == academy_id
    return False


def _clean_token(token):
    """Trim a token string and reject empty or overly long values."""
    if token is None:
        return None
    clean = str(token).strip()
    if not clean or len(clean) > MAX_TOKEN_LENGTH:
        return None
    return clean


def _safe_pdf_text(value):
    """Convert text to Latin-1 safely so fpdf2 core fonts never crash."""
    if value is None:
        return "-"
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return "-"
    return text.encode("latin-1", "replace").decode("latin-1")


def _require_positive_id(value, label):
    """Reject missing or non-positive integer ids."""
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValidationError(f"Choose a valid {label} id.")