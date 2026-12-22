"""Public academy and course pages and read-only catalog APIs."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.errors import NotFoundError
from app.services.catalog import (
    get_public_academy,
    get_public_course,
    list_public_academies,
    list_public_course_batches,
    list_public_courses,
)
from app.utils import page_data, templates

router = APIRouter()


@router.get("/")
def home(request: Request):
    """Show the approved academies on the public landing page."""
    context = page_data(request)
    context["academies"] = list_public_academies()
    return templates.TemplateResponse(
        request,
        "catalog/academies.html",
        context,
    )


@router.get("/academies")
def academies_page(request: Request):
    """List academies that have been approved by the platform."""
    context = page_data(request)
    context["academies"] = list_public_academies()
    return templates.TemplateResponse(
        request,
        "catalog/academies.html",
        context,
    )


@router.get("/academies/{academy_id}")
def academy_page(request: Request, academy_id: int):
    """Show one approved academy and its available courses."""
    academy = get_public_academy(academy_id)
    context = page_data(request)
    context.update(academy=academy, courses=list_public_courses(academy_id))
    return templates.TemplateResponse(
        request,
        "catalog/academy.html",
        context,
    )


@router.get("/courses/{course_id}")
def course_page(request: Request, course_id: int):
    """Show one available course at an approved academy."""
    course = get_public_course(course_id)
    context = page_data(request)
    context["course"] = course
    context["batches"] = list_public_course_batches(course_id)
    return templates.TemplateResponse(
        request,
        "catalog/course.html",
        context,
    )


@router.get("/api/academies")
def academies_api():
    """Return approved academies for public clients."""
    return list_public_academies()


@router.get("/api/academies/{academy_id}")
def academy_api(academy_id: int):
    """Return one approved academy without exposing pending records."""
    try:
        return get_public_academy(academy_id)
    except NotFoundError as error:
        return JSONResponse({"detail": str(error)}, status_code=404)


@router.get("/api/courses")
def courses_api(academy_id: int | None = None):
    """Return available courses at approved academies, optionally filtered."""
    return list_public_courses(academy_id)


@router.get("/api/courses/{course_id}")
def course_api(course_id: int):
    """Return one available course only if its academy is approved."""
    try:
        return get_public_course(course_id)
    except NotFoundError as error:
        return JSONResponse({"detail": str(error)}, status_code=404)


@router.get("/api/courses/{course_id}/batches")
def course_batches_api(course_id: int):
    """Return date-active batches only when the course is publicly visible."""
    try:
        get_public_course(course_id)
    except NotFoundError as error:
        return JSONResponse({"detail": str(error)}, status_code=404)
    return list_public_course_batches(course_id)
