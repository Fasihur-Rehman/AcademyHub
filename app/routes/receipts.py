"""Receipt list, detail page, QR code image, and PDF download routes."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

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
    result = verify_token(token, academy_id=academy_id)
    if result["valid"]:
        context = page_data(
            request, user=user, message="Valid receipt - allow student entry."
        )
        shown_token = ""
    else:
        context = page_data(request, user=user, error=result["reason"])
        shown_token = token.strip()
    context.update({"result": result, "submitted_token": shown_token})
    return templates.TemplateResponse(request, "receipts/verify.html", context)

def _load_for_viewer(receipt_id, user):
    """Fetch a receipt after enforcing student ownership or academy access."""
    academy_id = None if user["role"] == "student" else get_academy_id(user)
    return get_receipt_details(receipt_id, user["id"], user["role"], academy_id)