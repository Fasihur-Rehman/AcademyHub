"""Academy management pages."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import require_approved_academy, require_role
from app.errors import NotFoundError, ValidationError
from app.services.accounts import list_teachers
from app.services.batches import (
    close_batch,
    create_batch,
    list_academy_batches,
    update_batch,
)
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


@router.get("/academy/batches")
def batches_page(request: Request):
    """Show the signed-in approved academy's batches."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    return _batch_screen(request, user, academy_id)


@router.post("/academy/batches")
def add_batch(
    request: Request,
    course_id: str = Form(""),
    teacher_id: str = Form(""),
    name: str = Form(""),
    days: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    capacity: str = Form(""),
):
    """Create a batch only for an approved academy admin."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    try:
        create_batch(
            academy_id, course_id, teacher_id, name, days, start_time,
            end_time, start_date, end_date, capacity,
        )
    except (NotFoundError, ValidationError) as error:
        return _batch_screen(request, user, academy_id, error=str(error))
    request.session["message"] = "The batch was added."
    return RedirectResponse("/academy/batches", status_code=303)


@router.post("/academy/batches/{batch_id}/update")
def edit_batch(
    request: Request,
    batch_id: int,
    course_id: str = Form(""),
    teacher_id: str = Form(""),
    name: str = Form(""),
    days: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    capacity: str = Form(""),
):
    """Update an owned batch with atomic capacity and schedule checks."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    try:
        update_batch(
            academy_id, batch_id, course_id, teacher_id, name, days,
            start_time, end_time, start_date, end_date, capacity,
        )
    except (NotFoundError, ValidationError) as error:
        return _batch_screen(request, user, academy_id, error=str(error))
    request.session["message"] = "The batch was updated."
    return RedirectResponse("/academy/batches", status_code=303)


@router.post("/academy/batches/{batch_id}/close")
def close_academy_batch(request: Request, batch_id: int):
    """Close an owned batch without deleting enrollment history."""
    user = require_role(request, "academy_admin")
    academy_id = require_approved_academy(user)
    try:
        close_batch(academy_id, batch_id)
    except NotFoundError as error:
        return _batch_screen(request, user, academy_id, error=str(error))
    request.session["message"] = "The batch was closed."
    return RedirectResponse("/academy/batches", status_code=303)


def _batch_screen(request, user, academy_id, message=None, error=None):
    """Render the batch manager with only this academy's choices."""
    context = page_data(request, user=user, message=message, error=error)
    context["batches"] = list_academy_batches(academy_id)
    context["courses"] = [
        course for course in list_academy_courses(academy_id) if course["available"]
    ]
    context["teachers"] = list_teachers(academy_id)
    return templates.TemplateResponse(request, "academy/batches.html", context)
