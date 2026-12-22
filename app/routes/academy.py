"""Academy management pages: courses, batches and front desk class lists."""

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from app.auth import get_academy_id, require_approved_academy, require_role
from app.errors import NotAllowedError, NotFoundError, ValidationError
from app.services.accounts import list_teachers
from app.services.catalog import (
    add_batch,
    add_course,
    close_batch,
    get_batch,
    list_academy_batches,
    list_academy_courses,
    remove_course,
    update_batch,
    update_course,
)
from app.services.enrollment import list_batch_students
from app.services.profile import MAX_LOGO_BYTES, get_profile, update_academy_profile
from app.routes import reports
from app.utils import page_data, templates
from app.validators import LEVELS, PROGRAMS

router = APIRouter()
router.include_router(reports.router)


def _admin(request):
    """Return the academy admin and the id of their approved academy."""
    user = require_role(request, "academy_admin")
    return user, require_approved_academy(user)


def _show(request, name, user, error=None, message=None, **extra):
    """Render an academy page with the shared template values."""
    context = page_data(request, user=user, message=message, error=error)
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


def _course_page(request, user, academy_id, error=None, form=None):
    """Show the course list and the add form."""
    message = request.session.pop("message", None)
    return _show(request, "academy/courses.html", user, error=error, message=message,
                 courses=list_academy_courses(academy_id), form=form or {},
                 programs=PROGRAMS, levels=LEVELS)


@router.get("/academy/courses")
def courses_page(request: Request):
    """List this academy's courses."""
    user, academy_id = _admin(request)
    return _course_page(request, user, academy_id)


@router.post("/academy/courses")
async def courses_add(request: Request):
    """Add a course, then return to the list."""
    user, academy_id = _admin(request)
    form = dict(await request.form())
    form["user_id"] = user["id"]
    try:
        add_course(academy_id, form)
    except ValidationError as error:
        return _course_page(request, user, academy_id, str(error), form)
    return RedirectResponse("/academy/courses", status_code=303)


def _own_course_row(academy_id, course_id):
    """Return one course of this academy, or raise NotFoundError."""
    for course in list_academy_courses(academy_id):
        if course["id"] == course_id:
            return course
    raise NotFoundError("Course not found. Choose a course from your list.")


@router.get("/academy/courses/{course_id}")
def course_edit_page(request: Request, course_id: int):
    """Show the edit form for one course."""
    user, academy_id = _admin(request)
    course = _own_course_row(academy_id, course_id)
    return _show(request, "academy/course_edit.html", user, form=course,
                 programs=PROGRAMS, levels=LEVELS)


@router.post("/academy/courses/{course_id}")
async def course_edit(request: Request, course_id: int):
    """Save changes to a course."""
    user, academy_id = _admin(request)
    form = dict(await request.form())
    form["user_id"] = user["id"]
    try:
        update_course(academy_id, course_id, form)
    except ValidationError as error:
        form["id"] = course_id
        return _show(request, "academy/course_edit.html", user, error=str(error), form=form,
                     programs=PROGRAMS, levels=LEVELS)
    return RedirectResponse("/academy/courses", status_code=303)


@router.get("/academy/courses/{course_id}/remove")
def course_remove_page(request: Request, course_id: int):
    """Ask for confirmation before removing a course."""
    user, academy_id = _admin(request)
    return _show(request, "academy/course_remove.html", user,
                 course=_own_course_row(academy_id, course_id))


@router.post("/academy/courses/{course_id}/remove")
def course_remove(request: Request, course_id: int):
    """Remove or hide the course, then return to the list."""
    user, academy_id = _admin(request)
    result = remove_course(academy_id, course_id, user["id"])
    request.session["message"] = (
        "The course has enrollment history, so it was hidden from students."
        if result == "hidden" else "The course was deleted."
    )
    return RedirectResponse("/academy/courses", status_code=303)


def _batch_page(request, user, academy_id, error=None, form=None):
    """Show the batch list and the add form."""
    message = request.session.pop("message", None)
    return _show(request, "academy/batches.html", user, error=error, message=message,
                 batches=list_academy_batches(academy_id), form=form or {},
                 courses=_open_courses(academy_id), teachers=list_teachers(academy_id))


def _open_courses(academy_id):
    """Return the courses that can still receive batches."""
    return [course for course in list_academy_courses(academy_id) if course["available"]]


@router.get("/academy/batches")
def batches_page(request: Request):
    """List this academy's batches."""
    user, academy_id = _admin(request)
    return _batch_page(request, user, academy_id)


@router.post("/academy/batches")
async def batches_add(request: Request):
    """Add a batch, then return to the list."""
    user, academy_id = _admin(request)
    form = dict(await request.form())
    form["user_id"] = user["id"]
    try:
        add_batch(academy_id, form)
    except ValidationError as error:
        return _batch_page(request, user, academy_id, str(error), form)
    return RedirectResponse("/academy/batches", status_code=303)


def _own_batch_view(academy_id, batch_id):
    """Return a batch of this academy, or raise NotFoundError."""
    batch = get_batch(batch_id)
    if batch is None or batch["academy_id"] != academy_id:
        raise NotFoundError("Batch not found. Choose a batch from your list.")
    return batch


@router.get("/academy/batches/{batch_id}")
def batch_edit_page(request: Request, batch_id: int):
    """Show the edit form for one batch."""
    user, academy_id = _admin(request)
    batch = _own_batch_view(academy_id, batch_id)
    return _show(request, "academy/batch_edit.html", user, form=batch,
                 courses=_open_courses(academy_id), teachers=list_teachers(academy_id))


@router.post("/academy/batches/{batch_id}")
async def batch_edit(request: Request, batch_id: int):
    """Save changes to a batch."""
    user, academy_id = _admin(request)
    form = dict(await request.form())
    form["user_id"] = user["id"]
    try:
        update_batch(academy_id, batch_id, form)
    except ValidationError as error:
        form["id"] = batch_id
        return _show(request, "academy/batch_edit.html", user, error=str(error), form=form,
                     courses=_open_courses(academy_id), teachers=list_teachers(academy_id))
    return RedirectResponse("/academy/batches", status_code=303)


@router.get("/academy/batches/{batch_id}/close")
def batch_close_page(request: Request, batch_id: int):
    """Ask for confirmation before closing a batch."""
    user, academy_id = _admin(request)
    return _show(request, "academy/batch_close.html", user,
                 batch=_own_batch_view(academy_id, batch_id))


@router.post("/academy/batches/{batch_id}/close")
def batch_close(request: Request, batch_id: int):
    """Close a batch to new enrollments."""
    user, academy_id = _admin(request)
    close_batch(academy_id, batch_id, user["id"])
    request.session["message"] = "The batch is closed to new enrollments. Current students stay."
    return RedirectResponse("/academy/batches", status_code=303)


@router.get("/frontdesk/class-lists")
def class_lists(request: Request, batch_id: int = 0, q: str = ""):
    """Show the students of one batch of my academy, with a name search."""
    user = require_role(request, "front_desk", "academy_admin")
    academy_id = get_academy_id(user)
    batches = list_academy_batches(academy_id)
    students, chosen = [], None
    if batch_id:
        chosen = _own_batch_view(academy_id, batch_id)
        students = list_batch_students(batch_id)
        if q.strip():
            students = [row for row in students if q.strip().lower() in row["name"].lower()]
    return _show(request, "academy/class_lists.html", user, batches=batches,
                 chosen=chosen, students=students, q=q)


def _profile_page(request, user, academy_id, error=None, message=None, form=None):
    """Show the profile form with saved or just-typed values."""
    profile = form if form is not None else get_profile(academy_id)
    return _show(request, "academy/profile.html", user, error=error, message=message,
                 form=profile, logo_path=get_profile(academy_id)["logo_path"], programs=PROGRAMS)


@router.get("/academy/profile")
def profile_page(request: Request):
    """Show the academy profile form."""
    user, academy_id = _admin(request)
    return _profile_page(request, user, academy_id)


async def _read_logo(form):
    """Return the uploaded logo bytes, or None when no file was chosen."""
    upload = form.get("logo")
    if upload is None or not getattr(upload, "filename", ""):
        return None
    return await upload.read(MAX_LOGO_BYTES + 1)


@router.post("/academy/profile")
async def profile_save(request: Request):
    """Save the profile and the optional logo."""
    user, academy_id = _admin(request)
    form = await request.form()
    data = {key: form.get(key, "") for key in
            ("name", "description", "address", "contact", "working_hours", "programs")}
    data["user_id"] = user["id"]
    try:
        update_academy_profile(academy_id, data, await _read_logo(form))
    except ValidationError as error:
        return _profile_page(request, user, academy_id, error=str(error), form=data)
    return _profile_page(request, user, academy_id, message="Profile saved.")
