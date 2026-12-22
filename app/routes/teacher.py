"""Teacher class pages and the student timetable."""

from fastapi import APIRouter, Request

from app.auth import require_role
from app.services.enrollment import list_student_enrollments
from app.services.teacher import get_class_details, get_teacher_batches, group_by_day
from app.utils import page_data, templates

router = APIRouter()


def _show(request, name, user, **extra):
    """Render a page with the shared template values."""
    context = page_data(request, user=user)
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


@router.get("/teacher/classes")
def classes(request: Request):
    """List the signed-in teacher's current classes."""
    user = require_role(request, "teacher")
    return _show(request, "teacher/classes.html", user, batches=get_teacher_batches(user["id"]))


@router.get("/teacher/classes/{batch_id}")
def class_page(request: Request, batch_id: int):
    """Show one class with its active students. Other teachers' classes are refused."""
    user = require_role(request, "teacher")
    details = get_class_details(user["id"], batch_id)
    return _show(request, "teacher/class.html", user, **details)


@router.get("/timetable")
def timetable(request: Request):
    """Show a student's active enrollments by weekday."""
    user = require_role(request, "student")
    week = group_by_day(list_student_enrollments(user["id"]))
    return _show(request, "teacher/timetable.html", user, week=week)
