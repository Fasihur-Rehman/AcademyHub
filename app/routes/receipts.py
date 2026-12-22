"""Receipt list, detail page, QR code image, PDF download, and verification routes."""

import logging
import sqlite3

from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse, Response

from app.auth import get_academy_id, require_role
from app.services.receipts import (
    get_receipt_details,
    list_academy_receipts,
    list_student_receipts,
    make_qr_png,
    make_receipt_pdf,
    verify_token,
)
from app.utils import page_data, templates

logger = logging.getLogger(__name__)
router = APIRouter()
ALLOWED_VIEWERS = ("student", "academy_admin", "front_desk")
VERIFIERS = ("front_desk", "academy_admin")


@router.get("/receipts")
def receipts_list(request: Request):
    """Show the signed-in student's receipts or their academy's receipts."""
    user = require_role(request, *ALLOWED_VIEWERS)
    if user["role"] == "student":
        receipts = list_student_receipts(user["id"])
    else:
        receipts = list_academy_receipts(get_academy_id(user))
    context = page_data(request, user=user)
    context["receipts"] = receipts
    return templates.TemplateResponse(request, "receipts/list.html", context)


@router.get("/receipts/{receipt_id}")
def receipt_detail(request: Request, receipt_id: int):
    """Show one receipt with its embedded QR code and PDF download link."""
    user = require_role(request, *ALLOWED_VIEWERS)
    receipt = _load_for_viewer(receipt_id, user)
    context = page_data(request, user=user)
    context["receipt"] = receipt
    return templates.TemplateResponse(request, "receipts/detail.html", context)


@router.get("/receipts/{receipt_id}/qr")
def receipt_qr(request: Request, receipt_id: int):
    """Serve the receipt's QR code as an uncached PNG image."""
    user = require_role(request, *ALLOWED_VIEWERS)
    receipt = _load_for_viewer(receipt_id, user)
    png_bytes = make_qr_png(receipt["token"])
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/receipts/{receipt_id}/pdf")
def receipt_pdf(request: Request, receipt_id: int):
    """Serve the receipt as a downloadable PDF file."""
    user = require_role(request, *ALLOWED_VIEWERS)
    receipt = _load_for_viewer(receipt_id, user)
    pdf_bytes = make_receipt_pdf(receipt)
    filename = f"{receipt['number']}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/frontdesk/verify")
def verify_page(request: Request):
    """Show the QR camera scanner and manual token verification form."""
    user = require_role(request, *VERIFIERS)
    context = page_data(request, user=user)
    context.update({"result": None, "submitted_token": ""})
    return templates.TemplateResponse(request, "receipts/verify.html", context)


@router.post("/frontdesk/verify")
def verify_submit(request: Request, token: str = Form("")):
    """Check a scanned or pasted receipt token against the staff member's academy."""
    user = require_role(request, *VERIFIERS)
    academy_id = get_academy_id(user)
    try:
        result = verify_token(token, academy_id=academy_id)
    except sqlite3.Error:
        logger.exception("Receipt verification failed.")
        context = page_data(
            request, user=user, error="The receipt could not be verified. Try again."
        )
        context.update({"result": None, "submitted_token": token.strip()})
        return templates.TemplateResponse(
            request, "receipts/verify.html", context, status_code=500
        )
    if result["valid"]:
        context = page_data(
            request, user=user, message="Valid receipt - allow student entry."
        )
        shown_token = ""
    else:
        context = page_data(
            request, user=user, error=f"{result['result']}: {result['reason']}"
        )
        shown_token = token.strip()
    context.update({"result": result, "submitted_token": shown_token})
    return templates.TemplateResponse(request, "receipts/verify.html", context)


@router.get("/api/verify/{token}")
def api_verify(request: Request, token: str):
    """Verify a receipt token as JSON for front desk gate staff only."""
    user = require_role(request, "front_desk")
    academy_id = get_academy_id(user)
    try:
        result = verify_token(token, academy_id=academy_id)
    except sqlite3.Error:
        logger.exception("API receipt verification failed.")
        return JSONResponse(
            {
                "result": "Error",
                "valid": False,
                "reason": "The receipt could not be verified. Try again.",
                "receipt": None,
            },
            status_code=500,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        _api_verify_body(result),
        headers={"Cache-Control": "no-store"},
    )


def _api_verify_body(result):
    """Shape verification JSON without leaking other academies' student data."""
    receipt = result["receipt"]
    if not result["valid"] or receipt is None:
        return {
            "result": result["result"],
            "valid": False,
            "reason": result["reason"],
            "receipt": None,
        }
    return {
        "result": "Valid",
        "valid": True,
        "reason": "",
        "receipt": {
            "id": receipt["id"],
            "number": receipt["number"],
            "student_name": receipt["student_name"],
            "student_mobile": receipt["student_mobile"],
            "academy_name": receipt["academy_name"],
            "course_name": receipt["course_name"],
            "batch_name": receipt["batch_name"],
            "days": receipt["days"],
            "start_time": receipt["start_time"],
            "end_time": receipt["end_time"],
            "amount": receipt["amount"],
            "method": receipt["method"],
            "paid_at": receipt["paid_at"],
            "payment_status": receipt["payment_status"],
            "enrollment_status": receipt["enrollment_status"],
        },
    }


def _load_for_viewer(receipt_id, user):
    """Fetch a receipt after enforcing student ownership or academy access."""
    academy_id = None if user["role"] == "student" else get_academy_id(user)
    return get_receipt_details(receipt_id, user["id"], user["role"], academy_id)
