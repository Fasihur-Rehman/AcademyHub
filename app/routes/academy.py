"""Academy management pages."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import require_approved_academy, require_role
from app.errors import NotFoundError, ValidationError
from app.services.catalog import (
    create_course,
    list_academy_courses,
    remove_course,
    update_course,
)
from app.utils import page_data, templates

router = APIRouter()


@router.get("/academy/courses")
def courses_page(request: Request):
    """Show the signed-in approved academy's courses."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    return _course_screen(request, user, academy_id)


@router.post("/academy/courses")
def add_course(
    request: Request,
    name: str = Form(""),
    description: str = Form(""),
    program: str = Form(""),
    level: str = Form(""),
    fee: str = Form(""),
    duration_weeks: str = Form(""),
):
    """Create a course only for an approved academy admin."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    form = _course_form(name, description, program, level, fee, duration_weeks)
    try:
        create_course(academy_id, name, description, program, level, fee, duration_weeks)
    except ValidationError as error:
        return _course_screen(request, user, academy_id, error=str(error), form=form)
    request.session["message"] = "The course was added."
    return RedirectResponse("/academy/courses", status_code=303)


@router.post("/academy/courses/{course_id}/update")
def edit_course(
    request: Request,
    course_id: int,
    name: str = Form(""),
    description: str = Form(""),
    program: str = Form(""),
    level: str = Form(""),
    fee: str = Form(""),
    duration_weeks: str = Form(""),
):
    """Update a course owned by the signed-in approved academy."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    try:
        update_course(
            academy_id, course_id, name, description, program, level, fee, duration_weeks
        )
    except (NotFoundError, ValidationError) as error:
        return _course_screen(request, user, academy_id, error=str(error))
    request.session["message"] = "The course was updated."
    return RedirectResponse("/academy/courses", status_code=303)


@router.post("/academy/courses/{course_id}/remove")
def delete_course(request: Request, course_id: int):
    """Remove an empty course owned by the signed-in approved academy."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    try:
        remove_course(academy_id, course_id)
    except (NotFoundError, ValidationError) as error:
        return _course_screen(request, user, academy_id, error=str(error))
    request.session["message"] = "The course was removed."
    return RedirectResponse("/academy/courses", status_code=303)


def _course_screen(request, user, academy_id, message=None, error=None, form=None):
    """Render the course manager with the latest list."""
    context = page_data(request, user=user, message=message, error=error)
    context["courses"] = list_academy_courses(academy_id)
    context["form"] = form or _course_form("", "", "", "", "", "")
    return templates.TemplateResponse(request, "academy/courses.html", context)


def _course_form(name, description, program, level, fee, duration_weeks):
    """Retain submitted values after validation feedback."""
    return {
        "name": name,
        "description": description,
        "program": program,
        "level": level,
        "fee": fee,
        "duration_weeks": duration_weeks,
    }
