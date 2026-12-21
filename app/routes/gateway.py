"""Online payment page and the mock gateway API."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import require_role
from app.errors import NotFoundError, ValidationError
from app.services.gateway import (
    ONLINE_METHODS,
    mock_pay_result,
    mock_refund_result,
    pending_payment,
    take_online_payment,
)
from app.utils import page_data, templates

router = APIRouter()


def _show(request, name, user=None, message=None, error=None, **extra):
    """Render one gateway page."""
    context = page_data(request, user=user, message=message, error=error)
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


@router.get("/pay/{enrollment_id}")
def pay_form(request: Request, enrollment_id: int):
    """Show the fee and the online methods for one pending enrollment."""
    user = require_role(request, "student")
    row = pending_payment(user["id"], enrollment_id)
    return _show(
        request,
        "gateway/pay.html",
        user=user,
        enrollment=row,
        methods=ONLINE_METHODS,
    )


@router.post("/pay/{enrollment_id}")
async def pay_submit(
    request: Request,
    enrollment_id: int,
    method: str = Form(""),
    outcome: str = Form("paid"),
):
    """Send the fee to the mock gateway and store the answer."""
    user = require_role(request, "student")
    try:
        result = await take_online_payment(user["id"], enrollment_id, method, outcome)
    except (ValidationError, NotFoundError) as error:
        row = pending_payment(user["id"], enrollment_id)
        return _show(
            request,
            "gateway/pay.html",
            user=user,
            error=str(error),
            enrollment=row,
            methods=ONLINE_METHODS,
        )
    request.session["message"] = _pay_message(result)
    return RedirectResponse("/dashboard", status_code=303)


@router.post("/mock-gateway/pay")
async def mock_pay(request: Request):
    """Answer paid, declined, or unconfirmed. A slow outcome waits on purpose."""
    body = await request.json()
    return mock_pay_result(
        body.get("amount"),
        body.get("method"),
        body.get("reference"),
        body.get("outcome") or "paid",
    )


@router.post("/mock-gateway/refund")
async def mock_refund(request: Request):
    """Answer refunded or failed. A slow outcome waits on purpose."""
    body = await request.json()
    return mock_refund_result(
        body.get("amount"),
        body.get("method"),
        body.get("reference"),
        body.get("outcome") or "refunded",
    )


def _pay_message(result):
    """Explain the mock answer in one sentence."""
    status = result["status"]
    if status == "paid":
        return "Payment received. Your receipt number will appear under My courses."
    if status == "declined":
        return "The payment was declined. Try another method, or pay in cash at the front desk."
    return "The gateway did not finish in time. Your seat is still held while we check again."
