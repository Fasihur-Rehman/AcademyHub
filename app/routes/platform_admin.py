"""Academy registration and the platform admin review pages."""

import os

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse

from app.auth import require_role
from app.errors import NotFoundError, ValidationError
from app.services.platform_admin import (
    approve_academy,
    document_file,
    get_registration,
    list_pending_academies,
    reject_academy,
    submit_academy,
)
from app.utils import page_data, templates
from app.validators import PROGRAMS

router = APIRouter()


def _show(request, name, user=None, message=None, error=None, **extra):
    """Render one platform page with the shared template values."""
    context = page_data(request, user=user, message=message, error=error)
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


def _form_values(applicant, academy, programs):
    """Keep the typed values on the page when saving fails."""
    return {
        "name": applicant["name"],
        "email": applicant["email"],
        "mobile": applicant["mobile"],
        "academy_name": academy["name"],
        "area": academy["area"],
        "city": academy["city"],
        "address": academy["address"],
        "contact": academy["contact"],
        "academy_email": academy["email"],
        "description": academy["description"],
        "working_hours": academy["working_hours"],
        "programs": programs or [],
    }


@router.get("/register-academy")
def register_academy_form(request: Request):
    """Show the form that starts an academy application."""
    return _show(request, "platform/register_academy.html", programs=PROGRAMS, form={"programs": []})


@router.post("/register-academy")
async def register_academy(
    request: Request,
    name: str = Form(""),
    email: str = Form(""),
    mobile: str = Form(""),
    password: str = Form(""),
    academy_name: str = Form(""),
    area: str = Form(""),
    city: str = Form(""),
    address: str = Form(""),
    contact: str = Form(""),
    academy_email: str = Form(""),
    programs: list[str] = Form(None),
    description: str = Form(""),
    working_hours: str = Form(""),
    document: UploadFile = File(None),
):
    """Save the applicant and the academy, then ask them to wait."""
    applicant = {"name": name, "email": email, "mobile": mobile, "password": password}
    academy = _academy_fields(
        academy_name, area, city, address, contact, academy_email, programs, description, working_hours
    )
    try:
        content = b"" if document is None else await document.read()
        filename = "" if document is None else (document.filename or "")
        submit_academy(applicant, academy, {"filename": filename, "content": content})
    except ValidationError as error:
        form = _form_values(applicant, academy, programs)
        return _show(
            request,
            "platform/register_academy.html",
            error=str(error),
            programs=PROGRAMS,
            form=form,
        )
    request.session["message"] = (
        "Your academy is waiting for approval. Log in after a platform admin reviews it."
    )
    return RedirectResponse("/login", status_code=303)


@router.get("/platform/registrations")
def registrations(request: Request):
    """List academies that still need a decision."""
    user = require_role(request, "platform_admin")
    message = request.session.pop("message", None)
    rows = list_pending_academies()
    return _show(request, "platform/registrations.html", user=user, message=message, rows=rows)


@router.get("/platform/registrations/{academy_id}")
def registration_detail(request: Request, academy_id: int):
    """Show one application, its document, and the decision buttons."""
    user = require_role(request, "platform_admin")
    message = request.session.pop("message", None)
    return _detail(request, user, academy_id, message=message)


@router.get("/platform/registrations/{academy_id}/document")
def registration_document(request: Request, academy_id: int):
    """Send the uploaded document to the platform admin."""
    require_role(request, "platform_admin")
    academy = _academy_or_404(academy_id)
    path = document_file(academy["document_path"])
    return FileResponse(path, media_type=_media_type(path), filename=os.path.basename(path))


@router.post("/platform/registrations/{academy_id}/approve")
def approve(request: Request, academy_id: int):
    """Approve one pending academy."""
    user = require_role(request, "platform_admin")
    try:
        approve_academy(academy_id, user["id"])
    except (ValidationError, NotFoundError) as error:
        return _detail(request, user, academy_id, error=str(error))
    request.session["message"] = "The academy is approved."
    return RedirectResponse("/platform/registrations", status_code=303)


@router.post("/platform/registrations/{academy_id}/reject")
def reject(request: Request, academy_id: int, reason: str = Form("")):
    """Reject one pending academy. A reason is required."""
    user = require_role(request, "platform_admin")
    try:
        reject_academy(academy_id, user["id"], reason)
    except (ValidationError, NotFoundError) as error:
        return _detail(request, user, academy_id, error=str(error))
    request.session["message"] = "The academy was rejected."
    return RedirectResponse("/platform/registrations", status_code=303)


def _academy_fields(name, area, city, address, contact, email, programs, description, hours):
    """Collect the academy form into the dict the service expects."""
    return {
        "name": name,
        "area": area,
        "city": city,
        "address": address,
        "contact": contact,
        "email": email,
        "programs": programs,
        "description": description,
        "working_hours": hours,
    }


def _detail(request, user, academy_id, message=None, error=None):
    """Render the review page, or say the academy is missing."""
    academy = _academy_or_404(academy_id)
    return _show(
        request,
        "platform/registration.html",
        user=user,
        message=message,
        error=error,
        academy=academy,
    )


def _academy_or_404(academy_id):
    """Load a registration or raise NotFoundError."""
    academy = get_registration(academy_id)
    if academy is None:
        raise NotFoundError(
            "That registration was not found. Go back to the list and choose another academy."
        )
    return academy


def _media_type(path):
    """Choose a content type from the file extension."""
    extension = os.path.splitext(path)[1].lower()
    types = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
    return types.get(extension, "application/octet-stream")
