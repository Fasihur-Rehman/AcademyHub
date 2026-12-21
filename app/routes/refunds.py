"""Academy refund review routes (UC-20)."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import require_approved_academy, require_role
from app.errors import ValidationError
from app.services.refunds import decide_refund, list_academy_refunds
from app.utils import page_data, templates

router = APIRouter()


@router.get("/academy/refunds")
def refunds_page(request: Request):
    """Show refund requests for the signed-in admin's approved academy."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    message = request.session.pop("message", None)
    context = page_data(request, user=user, message=message)
    context["refunds"] = list_academy_refunds(academy_id)
    return templates.TemplateResponse(request, "refunds/list.html", context)


@router.post("/academy/refunds/{refund_id}/decide")
async def decide_refund_submit(
    request: Request,
    refund_id: int,
    action: str = Form(""),
    reason: str = Form(""),
    outcome: str = Form("refunded"),
):
    """Approve, retry, or reject one refund request belonging to this academy."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    if action not in ("approve", "reject"):
        return _refunds_error(request, user, academy_id, "Choose approve or reject.")
    try:
        result = await decide_refund(
            refund_id,
            academy_id,
            approve=(action == "approve"),
            reason=reason,
            actor_id=user["id"],
            outcome=outcome if outcome in ("refunded", "failed") else "refunded",
        )
    except ValidationError as exc:
        return _refunds_error(request, user, academy_id, str(exc))
    request.session["message"] = f"Refund #{refund_id} status is now {result['status']}."
    return RedirectResponse("/academy/refunds", status_code=303)


def _refunds_error(request, user, academy_id, error):
    """Re-render the academy refunds page with a readable error message."""
    context = page_data(request, user=user, error=error)
    context["refunds"] = list_academy_refunds(academy_id)
    return templates.TemplateResponse(
        request, "refunds/list.html", context, status_code=400
    )
