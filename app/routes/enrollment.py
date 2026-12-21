"""Enrollment confirmation routes (UC-04)."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import require_approved_academy, require_role
from app.errors import ValidationError
from app.services.enrollment import (
    create_enrollment,
    get_academy_enrollment_detail,
    get_batch_for_confirm,
    get_student_enrollment_detail,
    get_student_hold,
    list_academy_enrollments,
    list_academy_filter_options,
)
from app.services.refunds import academy_cancel_enrollment, cancel_enrollment
from app.utils import page_data, templates

router = APIRouter()


@router.get("/enroll/{batch_id}")
def confirm_page(request: Request, batch_id: int, enrolled: int = 0):
    """Show batch details before confirming, or the held seat summary after submit."""
    user = require_role(request, "student")
    batch = get_batch_for_confirm(batch_id)
    held = get_student_hold(user["id"], enrolled, batch_id) if enrolled > 0 else None
    if held is not None:
        message = f"Seat held for 24 hours. Enrollment ID: #{held['id']}."
        context = page_data(request, user=user, message=message)
        context.update({"batch": batch, "held": held, "can_enroll": False})
    else:
        reason = _batch_block_reason(batch)
        context = page_data(request, user=user, error=reason)
        context.update({"batch": batch, "held": None, "can_enroll": reason is None})
    return templates.TemplateResponse(request, "enrollment/confirm.html", context)


@router.post("/enroll/{batch_id}")
def confirm_submit(request: Request, batch_id: int):
    """Create a 24-hour pending hold and redirect to the confirmation view."""
    user = require_role(request, "student")
    try:
        enrollment_id = create_enrollment(user["id"], batch_id)
    except ValidationError as exc:
        if batch_id <= 0:
            raise
        batch = get_batch_for_confirm(batch_id)
        context = page_data(request, user=user, error=str(exc))
        context.update({"batch": batch, "held": None, "can_enroll": False})
        return templates.TemplateResponse(
            request, "enrollment/confirm.html", context, status_code=400
        )
    return RedirectResponse(
        url=f"/enroll/{batch_id}?enrolled={enrollment_id}", status_code=303
    )


def _batch_block_reason(batch):
    """Return a plain reason this batch cannot be enrolled in, or None."""
    if batch["academy_status"] != "approved":
        return "This academy is not currently accepting enrollments."
    if batch["available"] != 1:
        return "This course is no longer available for enrollment."
    if batch["closed"] != 0:
        return "This batch is closed for new enrollments."
    if batch["seats_left"] <= 0:
        return "This batch has no free seats left."
    return None


@router.get("/academy/enrollments")
def academy_enrollments_page(
    request: Request,
    q: str = "",
    course_id: str = "",
    batch_id: str = "",
    status: str = "",
):
    """List and filter enrollments for the signed-in admin's approved academy."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    parsed_course = _optional_int(course_id)
    parsed_batch = _optional_int(batch_id)
    options = list_academy_filter_options(academy_id)
    enrollments = list_academy_enrollments(
        academy_id,
        search=q,
        course_id=parsed_course,
        batch_id=parsed_batch,
        status=status,
    )
    context = page_data(request, user=user, message=request.session.pop("message", None))
    context.update(
        {
            "enrollments": enrollments,
            "courses": options["courses"],
            "batches": options["batches"],
            "filters": {
                "q": q.strip(),
                "course_id": course_id.strip(),
                "batch_id": batch_id.strip(),
                "status": status.strip(),
            },
        }
    )
    return templates.TemplateResponse(request, "enrollment/academy_list.html", context)


@router.get("/academy/enrollments/{enrollment_id}")
def academy_enrollment_detail(request: Request, enrollment_id: int):
    """Show one enrollment belonging to the admin's academy."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    item = get_academy_enrollment_detail(enrollment_id, academy_id)
    context = page_data(request, user=user, message=request.session.pop("message", None))
    context["item"] = item
    return templates.TemplateResponse(request, "enrollment/academy_detail.html", context)


@router.post("/academy/enrollments/{enrollment_id}/cancel")
def academy_enrollment_cancel(
    request: Request,
    enrollment_id: int,
    reason: str = Form(""),
):
    """Cancel one enrollment belonging to this academy and queue a refund if paid."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    try:
        result = academy_cancel_enrollment(academy_id, user["id"], enrollment_id, reason)
    except ValidationError as exc:
        item = get_academy_enrollment_detail(enrollment_id, academy_id)
        context = page_data(request, user=user, error=str(exc))
        context["item"] = item
        return templates.TemplateResponse(
            request, "enrollment/academy_detail.html", context, status_code=400
        )
    if result["refund_id"] is not None:
        request.session["message"] = (
            f"Enrollment cancelled. Pending refund #{result['refund_id']} created."
        )
    else:
        request.session["message"] = "Enrollment cancelled and the seat was released."
    return RedirectResponse(f"/academy/enrollments/{enrollment_id}", status_code=303)


@router.get("/enrollments/{enrollment_id}/cancel")
def student_cancel_page(request: Request, enrollment_id: int):
    """Show the confirmation page before a student cancels an enrollment."""
    user = require_role(request, "student")
    item = get_student_enrollment_detail(enrollment_id, user["id"])
    context = page_data(request, user=user)
    context.update({"item": item, "submitted_reason": ""})
    return templates.TemplateResponse(request, "enrollment/cancel_confirm.html", context)


@router.post("/enrollments/{enrollment_id}/cancel")
def student_cancel_submit(
    request: Request,
    enrollment_id: int,
    reason: str = Form(""),
):
    """Cancel the student's enrollment and create a refund request if paid."""
    user = require_role(request, "student")
    try:
        result = cancel_enrollment(user["id"], enrollment_id, reason)
    except ValidationError as exc:
        item = get_student_enrollment_detail(enrollment_id, user["id"])
        context = page_data(request, user=user, error=str(exc))
        context.update({"item": item, "submitted_reason": reason.strip()})
        return templates.TemplateResponse(
            request, "enrollment/cancel_confirm.html", context, status_code=400
        )
    if result["refund_id"] is not None:
        request.session["message"] = (
            f"Enrollment cancelled. Refund request #{result['refund_id']} is pending."
        )
    else:
        request.session["message"] = "Enrollment cancelled and the seat was released."
    return RedirectResponse("/my-courses", status_code=303)


def _optional_int(value):
    """Parse a positive integer filter field, returning None when blank or invalid."""
    text = str(value or "").strip()
    if text.isdigit() and int(text) > 0:
        return int(text)
    return None
