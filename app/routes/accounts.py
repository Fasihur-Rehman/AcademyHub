"""Account pages for registration, login, and the role dashboards."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import require_role
from app.errors import ValidationError
from app.services.accounts import (
    admin_academy,
    change_password,
    create_user,
    end_session,
    login_user,
)
from app.utils import current_time, page_data, templates

router = APIRouter()

LEVELS = ["", "9th", "10th", "1st Year", "2nd Year"]


def _show(request, name, user=None, message=None, error=None, **extra):
    """Render one account page with the shared template values."""
    context = page_data(request, user=user, message=message, error=error)
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


def _remember(request, user):
    """Store the login so later pages can check the role."""
    request.session["user_id"] = user["id"]
    request.session["session_version"] = user["session_version"]
    request.session["last_seen"] = current_time()


@router.get("/register")
def register_form(request: Request):
    """Show the student registration form."""
    return _show(request, "accounts/register.html", levels=LEVELS, form={})


@router.post("/register")
def register_student(
    request: Request,
    name: str = Form(""),
    email: str = Form(""),
    mobile: str = Form(""),
    password: str = Form(""),
    level: str = Form(""),
):
    """Create a student account, then send the person to log in."""
    try:
        create_user(name, email, mobile, password, "student", level)
    except ValidationError as error:
        form = {"name": name, "email": email, "mobile": mobile, "level": level}
        return _show(request, "accounts/register.html", error=str(error), levels=LEVELS, form=form)
    request.session["message"] = "Your account is ready. Log in with the email and password you entered."
    return RedirectResponse("/login", status_code=303)


@router.get("/login")
def login_form(request: Request):
    """Show the login form, including a message left by another page."""
    message = request.session.pop("message", None)
    return _show(request, "accounts/login.html", message=message, form={})


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form("")):
    """Check the password and open the dashboard for that role."""
    try:
        user = login_user(email, password)
    except ValidationError as error:
        return _show(request, "accounts/login.html", error=str(error), form={"email": email})
    _remember(request, user)
    if user["must_change_password"]:
        return RedirectResponse("/change-password", status_code=303)
    return RedirectResponse("/dashboard", status_code=303)


@router.get("/logout")
def logout(request: Request):
    """End this session so the old cookie cannot be reused."""
    user_id = request.session.get("user_id")
    if user_id is not None:
        end_session(user_id)
    request.session.clear()
    request.session["message"] = "You have logged out."
    return RedirectResponse("/login", status_code=303)


@router.get("/change-password")
def change_password_form(request: Request):
    """Show the form that replaces the current password."""
    user = require_role(request)
    return _show(request, "accounts/change_password.html", user=user)


@router.post("/change-password")
def change_password_submit(
    request: Request,
    current_password: str = Form(""),
    new_password: str = Form(""),
    confirm_password: str = Form(""),
):
    """Save a new password and keep this person signed in."""
    user = require_role(request)
    if new_password != confirm_password:
        error = "Enter the same new password in both boxes."
        return _show(request, "accounts/change_password.html", user=user, error=error)
    try:
        version = change_password(user["id"], current_password, new_password)
    except ValidationError as error:
        return _show(request, "accounts/change_password.html", user=user, error=str(error))
    request.session["session_version"] = version
    request.session["last_seen"] = current_time()
    request.session["message"] = "Your password has been changed."
    return RedirectResponse("/dashboard", status_code=303)


@router.get("/dashboard")
def dashboard(request: Request):
    """Show the links for the signed-in role."""
    user = require_role(request)
    message = request.session.pop("message", None)
    return _show(
        request,
        "accounts/dashboard.html",
        user=user,
        message=message,
        academy_note=_academy_note(user),
    )


def _academy_note(user):
    """Explain an academy admin's approval state."""
    if user["role"] != "academy_admin":
        return ""
    academy = admin_academy(user["id"])
    if academy is None:
        return "No academy is linked to this account yet."
    status = academy["status"]
    name = academy["name"]
    if status == "approved":
        return f"{name} is approved."
    if status == "rejected":
        reason = academy["reject_reason"] or "No reason was recorded."
        return f"{name} was not approved. Reason: {reason}"
    if status == "suspended":
        return f"{name} is suspended. Contact the platform admin."
    return f"{name} is waiting for approval. Management pages stay closed until then."
