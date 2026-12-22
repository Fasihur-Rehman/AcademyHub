"""AcademyHub web application."""

import logging
import os
import secrets

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.database import init_db
from app.jobs import start_jobs
from app.errors import NotAllowedError, NotFoundError, PasswordChangeRequired, ValidationError
from app.routes import (
    academy,
    accounts,
    catalog,
    enrollment,
    gateway,
    notices,
    notifications,
    payments,
    platform_admin,
    receipts,
    refunds,
    reports,
    teacher,
)
from app.utils import data_path, page_data, resource_path, templates

logger = logging.getLogger(__name__)


def load_secret():
    """Read the session secret from the environment or a local file.

    The file stays out of Git. Set ACADEMYHUB_SECRET to choose the value yourself.
    """
    from_env = os.environ.get("ACADEMYHUB_SECRET")
    if from_env:
        return from_env
    path = data_path("secret.key")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            saved = handle.read().strip()
        if saved:
            return saved
    secret = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(secret)
    return secret


def create_app():
    """Build the site, create missing tables, and attach the error pages."""
    logging.basicConfig(level=logging.INFO)
    init_db()
    app = FastAPI(title="AcademyHub", lifespan=start_jobs)
    app.add_middleware(SessionMiddleware, secret_key=load_secret(), same_site="lax")
    _mount_routes(app)
    _mount_errors(app)
    static_dir = resource_path(os.path.join("app", "static"))
    app.mount("/static", StaticFiles(directory=static_dir), name="static")
    return app


def _mount_routes(app):
    """Include every member's router. Routes are filled in by their owner."""
    for module in (
        accounts,
        platform_admin,
        gateway,
        notifications,
        catalog,
        academy,
        teacher,
        notices,
        enrollment,
        payments,
        receipts,
        refunds,
        reports,
    ):
        app.include_router(module.router)


def _mount_errors(app):
    """Show a login redirect, a refusal, or a friendly error page."""
    app.add_exception_handler(NotAllowedError, not_allowed)
    app.add_exception_handler(PasswordChangeRequired, password_change)
    app.add_exception_handler(NotFoundError, missing_record)
    app.add_exception_handler(ValidationError, invalid_input)
    app.add_exception_handler(404, missing_page)
    app.add_exception_handler(Exception, unexpected)


async def password_change(request, exc):
    """Send the person to the password page before any other page."""
    return RedirectResponse(url="/change-password", status_code=303)


async def not_allowed(request, exc):
    """Send a signed-out visitor to login, and everyone else to a 403 page."""
    if not exc.logged_in:
        return RedirectResponse(url="/login", status_code=303)
    return _error_page(request, 403, "Access denied", str(exc))


async def missing_record(request, exc):
    """Explain that a record is missing."""
    return _error_page(request, 404, "Not found", str(exc))


async def invalid_input(request, exc):
    """Explain how to correct the input."""
    return _error_page(request, 400, "Check your input", str(exc))


async def missing_page(request, exc):
    """Explain that the address is not part of AcademyHub."""
    detail = "That address is not on AcademyHub. Check the link or go back to the home page."
    if exc.status_code != 404:
        detail = str(exc.detail)
    return _error_page(request, exc.status_code, "Page not found", detail)


async def unexpected(request, exc):
    """Hide the internal error and leave a note in the server log."""
    logger.exception("Unexpected error: %s", exc)
    detail = "The page could not be shown. Try again. If it keeps happening, tell the AcademyHub team."
    return _error_page(request, 500, "Something went wrong", detail)


def _error_page(request, status, heading, detail):
    """Render one friendly error page."""
    context = page_data(request)
    context["heading"] = heading
    context["detail"] = detail
    return templates.TemplateResponse(request, "error.html", context, status_code=status)


app = create_app()
