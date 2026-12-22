"""Public academy and course pages, and the public JSON API."""

import os
import re

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from app.auth import require_role
from app.errors import NotAllowedError, NotFoundError, PasswordChangeRequired
from app.services.profile import LOGO_FOLDER
from app.services.catalog import get_academy, get_course_details, search_academies
from app.utils import data_path, page_data, templates
from app.validators import LEVELS, PROGRAMS

router = APIRouter()

PUBLIC_ACADEMY_KEYS = ("id", "name", "area", "city", "programs", "working_hours")


def _current_user(request):
    """Return the signed-in user, or None for a visitor."""
    try:
        return require_role(request)
    except (NotAllowedError, PasswordChangeRequired):
        return None


def _show(request, name, error=None, **extra):
    """Render a public page with the shared template values."""
    context = page_data(request, user=_current_user(request), error=error)
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


@router.get("/")
def home(request: Request):
    """Show the search form and every approved academy."""
    return academies(request)


@router.get("/academies")
def academies(request: Request, name: str = "", area: str = "", program: str = "", level: str = ""):
    """Search approved academies. All filters work together."""
    found = search_academies(name, area, program, level)
    form = {"name": name, "area": area, "program": program, "level": level}
    return _show(request, "catalog/academies.html", academies=found, form=form,
                 programs=PROGRAMS, levels=LEVELS)


@router.get("/academies/{academy_id}")
def academy_profile(request: Request, academy_id: int):
    """Show one approved academy and its courses."""
    return _show(request, "catalog/academy.html", academy=get_academy(academy_id))


@router.get("/courses/{course_id}")
def course_page(request: Request, course_id: int):
    """Show a course; a removed course returns to the academy list with a message."""
    try:
        course = get_course_details(course_id)
    except NotFoundError as error:
        return _show(request, "catalog/academies.html", error=str(error),
                     academies=search_academies(), form={}, programs=PROGRAMS, levels=LEVELS)
    return _show(request, "catalog/course.html", course=course)


@router.get("/api/academies")
def api_academies(name: str = "", area: str = "", program: str = "", level: str = ""):
    """Return approved academies as JSON, public fields only."""
    found = search_academies(name, area, program, level)
    return [{key: row[key] for key in PUBLIC_ACADEMY_KEYS} for row in found]


@router.get("/api/courses/{course_id}")
def api_course(course_id: int):
    """Return one public course with its open batches as JSON."""
    course = get_course_details(course_id)
    for batch in course["batches"]:
        batch.pop("qualification", None)
    return course


@router.get("/logos/{name}")
def logo_file(name: str):
    """Serve an uploaded logo. Only names made by the upload code are accepted."""
    if re.fullmatch(r"[0-9a-f]{32}\.(png|jpg)", name) is None:
        raise NotFoundError("That logo does not exist.")
    path = data_path(os.path.join(LOGO_FOLDER, name))
    if not os.path.isfile(path):
        raise NotFoundError("That logo does not exist.")
    return FileResponse(path)
