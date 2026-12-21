"""Student courses, front-desk cash payment, and walk-in enrollment routes."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import get_academy_id, require_role
from app.errors import ValidationError
from app.services.accounts import create_user
from app.services.enrollment import create_enrollment, list_student_enrollments
from app.services.payments import (
    get_enrollment_fee_for_academy,
    get_open_academy_batch,
    get_student_receipt_map,
    list_open_academy_batches,
    list_pending_academy_enrollments,
    record_payment,
)
from app.utils import page_data, templates
from app.validators import LEVELS

router = APIRouter()
DESK_ROLES = ("front_desk", "academy_admin")


@router.get("/my-courses")
def my_courses(request: Request):
    """Show the signed-in student's enrollments and links to issued receipts."""
    user = require_role(request, "student")
    enrollments = list_student_enrollments(user["id"])
    receipt_map = get_student_receipt_map(user["id"])
    context = page_data(request, user=user)
    context.update({"enrollments": enrollments, "receipt_map": receipt_map})
    return templates.TemplateResponse(request, "payments/my_courses.html", context)


@router.get("/frontdesk/cash")
def cash_page(request: Request, held: int = 0):
    """List pending enrollments for this academy and show the cash payment form."""
    user = require_role(request, *DESK_ROLES)
    academy_id = get_academy_id(user)
    message = (
        f"Walk-in seat held as Enrollment #{held}. Collect cash below to activate it."
        if held > 0
        else None
    )
    context = page_data(request, user=user, message=message)
    context.update(
        {
            "pending": list_pending_academy_enrollments(academy_id),
            "submitted_enrollment_id": str(held) if held > 0 else "",
            "submitted_reference": "",
        }
    )
    return templates.TemplateResponse(request, "payments/cash.html", context)


@router.post("/frontdesk/cash")
def cash_submit(
    request: Request,
    enrollment_id: str = Form(""),
    reference: str = Form(""),
):
    """Record a cash payment for an academy enrollment and open its receipt."""
    user = require_role(request, *DESK_ROLES)
    academy_id = get_academy_id(user)
    try:
        parsed_id = _parse_positive_int(enrollment_id, "enrollment ID")
        fee = get_enrollment_fee_for_academy(parsed_id, academy_id)
        receipt_id = record_payment(
            parsed_id, fee, "cash", staff_id=user["id"], reference=reference
        )
    except ValidationError as exc:
        context = page_data(request, user=user, error=str(exc))
        context.update(
            {
                "pending": list_pending_academy_enrollments(academy_id),
                "submitted_enrollment_id": enrollment_id.strip(),
                "submitted_reference": reference.strip(),
            }
        )
        return templates.TemplateResponse(
            request, "payments/cash.html", context, status_code=400
        )
    return RedirectResponse(url=f"/receipts/{receipt_id}", status_code=303)


@router.get("/frontdesk/walkin")
def walkin_page(request: Request):
    """Show the walk-in student registration and enrollment form."""
    user = require_role(request, *DESK_ROLES)
    academy_id = get_academy_id(user)
    context = page_data(request, user=user)
    context.update(
        {
            "batches": list_open_academy_batches(academy_id),
            "levels": LEVELS,
            "form": {
                "name": "",
                "mobile": "",
                "level": "",
                "batch_id": "",
                "reference": "",
                "collect_cash": "1",
            },
        }
    )
    return templates.TemplateResponse(request, "payments/walkin.html", context)


@router.post("/frontdesk/walkin")
def walkin_submit(
    request: Request,
    name: str = Form(""),
    mobile: str = Form(""),
    level: str = Form(""),
    batch_id: str = Form(""),
    collect_cash: str = Form(""),
    reference: str = Form(""),
):
    """Create a walk-in student, reserve a seat, and optionally record cash."""
    user = require_role(request, *DESK_ROLES)
    academy_id = get_academy_id(user)
    form_data = {
        "name": name.strip(),
        "mobile": mobile.strip(),
        "level": level.strip(),
        "batch_id": batch_id.strip(),
        "reference": reference.strip(),
        "collect_cash": collect_cash,
    }
    try:
        parsed_batch_id = _parse_positive_int(batch_id, "batch")
        batch = get_open_academy_batch(parsed_batch_id, academy_id)
        student_id = create_user(
            form_data["name"],
            None,
            form_data["mobile"],
            None,
            "student",
            form_data["level"] or None,
        )
        enrollment_id = create_enrollment(student_id, parsed_batch_id)
    except ValidationError as exc:
        context = page_data(request, user=user, error=str(exc))
        context.update(
            {
                "batches": list_open_academy_batches(academy_id),
                "levels": LEVELS,
                "form": form_data,
            }
        )
        return templates.TemplateResponse(
            request, "payments/walkin.html", context, status_code=400
        )
    if collect_cash == "1":
        try:
            receipt_id = record_payment(
                enrollment_id,
                batch["fee"],
                "cash",
                staff_id=user["id"],
                reference=reference,
            )
            return RedirectResponse(url=f"/receipts/{receipt_id}", status_code=303)
        except ValidationError:
            return RedirectResponse(
                url=f"/frontdesk/cash?held={enrollment_id}", status_code=303
            )
    return RedirectResponse(
        url=f"/frontdesk/cash?held={enrollment_id}", status_code=303
    )


def _parse_positive_int(value, label):
    """Parse a positive integer string from an HTML form field."""
    text = str(value).strip()
    if not text.isdigit() or int(text) <= 0:
        raise ValidationError(f"Enter a valid {label}.")
    return int(text)
