"""Student courses, front-desk cash payment, and walk-in enrollment routes."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import get_academy_id, require_role
from app.errors import ValidationError
from app.services.enrollment import list_student_enrollments
from app.services.payments import (
    create_walkin_enrollment,
    find_students_by_mobile,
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
    context = page_data(request, user=user, message=request.session.pop("message", None))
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
def walkin_page(request: Request, mobile: str = ""):
    """Show the walk-in form and optionally look up existing students by mobile."""
    user = require_role(request, *DESK_ROLES)
    academy_id = get_academy_id(user)
    matches = []
    error = None
    message = None
    if mobile.strip():
        try:
            matches = find_students_by_mobile(mobile)
            if matches:
                message = "Existing students found for this mobile. Select one or register a new sibling."
            else:
                message = "No existing student found with this mobile number."
        except ValidationError as exc:
            error = str(exc)
    form_data = _walkin_form(mobile=mobile.strip())
    return _render_walkin(request, user, academy_id, form_data, matches, message, error)


@router.post("/frontdesk/walkin")
def walkin_submit(
    request: Request,
    name: str = Form(""),
    mobile: str = Form(""),
    level: str = Form(""),
    batch_id: str = Form(""),
    student_id: str = Form(""),
    confirm_new: str = Form(""),
    collect_cash: str = Form(""),
    reference: str = Form(""),
):
    """Enroll an existing student by mobile match or create a new walk-in student."""
    user = require_role(request, *DESK_ROLES)
    academy_id = get_academy_id(user)
    form_data = _walkin_form(
        name=name.strip(),
        mobile=mobile.strip(),
        level=level.strip(),
        batch_id=batch_id.strip(),
        student_id=student_id.strip(),
        confirm_new=confirm_new,
        collect_cash=collect_cash,
        reference=reference.strip(),
    )
    matches = []
    try:
        parsed_batch_id = _parse_positive_int(batch_id, "batch")
        batch = get_open_academy_batch(parsed_batch_id, academy_id)
        chosen_id = _parse_optional_student_id(student_id)
        if chosen_id is None:
            matches = find_students_by_mobile(form_data["mobile"])
            if matches and confirm_new != "1":
                return _render_walkin(
                    request,
                    user,
                    academy_id,
                    form_data,
                    matches,
                    message="Students already use this mobile number. Confirm the right name or register a new student.",
                    status_code=200,
                )
        enrollment_id = create_walkin_enrollment(
            form_data["name"],
            form_data["mobile"],
            form_data["level"],
            parsed_batch_id,
            student_id=chosen_id,
        )
    except ValidationError as exc:
        return _render_walkin(
            request, user, academy_id, form_data, matches, error=str(exc), status_code=400
        )
    return _finish_walkin_payment(user, enrollment_id, batch["fee"], collect_cash, reference)


def _walkin_form(**overrides):
    """Build default walk-in form fields with overrides applied."""
    data = {
        "name": "",
        "mobile": "",
        "level": "",
        "batch_id": "",
        "student_id": "",
        "confirm_new": "",
        "reference": "",
        "collect_cash": "1",
    }
    data.update(overrides)
    return data


def _parse_optional_student_id(value):
    """Return a positive integer student id, or None when creating a new student."""
    text = str(value).strip()
    if not text or text == "new":
        return None
    return _parse_positive_int(text, "existing student")


def _render_walkin(request, user, academy_id, form_data, matches, message=None, error=None, status_code=200):
    """Render the walk-in page with open batches and optional mobile matches."""
    context = page_data(request, user=user, message=message, error=error)
    context.update(
        {
            "batches": list_open_academy_batches(academy_id),
            "levels": LEVELS,
            "matches": matches,
            "form": form_data,
        }
    )
    return templates.TemplateResponse(
        request, "payments/walkin.html", context, status_code=status_code
    )


def _finish_walkin_payment(user, enrollment_id, fee, collect_cash, reference):
    """Optionally take cash immediately or send the desk to the cash page."""
    if collect_cash == "1":
        try:
            receipt_id = record_payment(
                enrollment_id, fee, "cash", staff_id=user["id"], reference=reference
            )
            return RedirectResponse(url=f"/receipts/{receipt_id}", status_code=303)
        except ValidationError:
            pass
    return RedirectResponse(
        url=f"/frontdesk/cash?held={enrollment_id}", status_code=303
    )


def _parse_positive_int(value, label):
    """Parse a positive integer string from an HTML form field."""
    text = str(value).strip()
    if not text.isdigit() or int(text) <= 0:
        raise ValidationError(f"Enter a valid {label}.")
    return int(text)
