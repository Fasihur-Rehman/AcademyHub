"""Enrollment confirmation routes (UC-04)."""

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from app.auth import require_role
from app.errors import ValidationError
from app.services.enrollment import (
    create_enrollment,
    get_batch_for_confirm,
    get_student_hold,
)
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
