"""Account pages for registration, login, and the role dashboards."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import require_approved_academy, require_role
from app.errors import NotFoundError, ValidationError
from app.services.accounts import (
    admin_academy,
    change_password,
    create_staff,
    create_user,
    deactivate_staff,
    end_session,
    list_staff,
    login_user,
    update_staff,
)
from app.services.notifications import list_user_notifications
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
        notices=list_user_notifications(user["id"]),
    )


@router.get("/academy/staff")
def staff_page(request: Request):
    """Show the staff list and the form for a new teacher or front desk user."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    message = request.session.pop("message", None)
    return _staff_screen(request, user, academy_id, message=message)


@router.post("/academy/staff")
def add_staff(
    request: Request,
    name: str = Form(""),
    email: str = Form(""),
    mobile: str = Form(""),
    role: str = Form(""),
    qualification: str = Form(""),
    subjects: str = Form(""),
    experience: str = Form(""),
    confirm_link: str = Form(""),
):
    """Create a staff account, or link an existing teacher after confirmation."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    form = _staff_form(name, email, mobile, role, qualification, subjects, experience)
    try:
        result = create_staff(
            academy_id,
            name,
            email,
            mobile,
            role,
            qualification,
            subjects,
            experience,
            confirm_link == "yes",
        )
    except (ValidationError, NotFoundError) as error:
        return _staff_screen(request, user, academy_id, error=str(error), form=form)
    if result["needs_confirmation"]:
        return _staff_screen(request, user, academy_id, confirm=result, form=form)
    request.session["message"] = _staff_message(result)
    return RedirectResponse("/academy/staff", status_code=303)


@router.post("/academy/staff/{user_id}/update")
def edit_staff(
    request: Request,
    user_id: int,
    name: str = Form(""),
    mobile: str = Form(""),
    qualification: str = Form(""),
    subjects: str = Form(""),
    experience: str = Form(""),
):
    """Save a change to one person on this academy's staff list."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    try:
        update_staff(academy_id, user_id, name, mobile, qualification, subjects, experience)
    except (ValidationError, NotFoundError) as error:
        return _staff_screen(request, user, academy_id, error=str(error))
    request.session["message"] = "The staff details were saved."
    return RedirectResponse("/academy/staff", status_code=303)


@router.post("/academy/staff/{user_id}/deactivate")
def deactivate(request: Request, user_id: int):
    """Deactivate a teacher or front desk account that has no class here."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    try:
        deactivate_staff(academy_id, user_id)
    except (ValidationError, NotFoundError) as error:
        return _staff_screen(request, user, academy_id, error=str(error))
    request.session["message"] = "The account was deactivated."
    return RedirectResponse("/academy/staff", status_code=303)


def _staff_screen(request, user, academy_id, message=None, error=None, form=None, confirm=None):
    """Render the staff page with the current list."""
    return _show(
        request,
        "accounts/staff.html",
        user=user,
        message=message,
        error=error,
        staff=list_staff(academy_id),
        form=form or _blank_staff_form(),
        confirm=confirm,
    )


def _staff_form(name, email, mobile, role, qualification, subjects, experience):
    """Keep the typed staff values when the page is shown again."""
    return {
        "name": name,
        "email": email,
        "mobile": mobile,
        "role": role,
        "qualification": qualification,
        "subjects": subjects,
        "experience": experience,
    }


def _blank_staff_form():
    """Return an empty staff form."""
    return _staff_form("", "", "", "teacher", "", "", "")


def _staff_message(result):
    """Explain a new password once, or say that an existing teacher was linked."""
    if result["temporary_password"]:
        password = result["temporary_password"]
        name = result["name"]
        return (
            f"Temporary password for {name}: {password}. "
            "It is shown only this once. Ask them to change it at the next login."
        )
    return f"{result['name']} is now linked to your academy."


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
