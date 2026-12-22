"""Board notices page. The scrape runs in a worker thread with a time limit."""

import asyncio
import logging
import sqlite3

from fastapi import APIRouter, Request

from app.routes.catalog import _current_user
from app.services.notices import NoticeScrapeError, list_notices, save_notices, scrape_board_notices
from app.utils import page_data, templates

router = APIRouter()
logger = logging.getLogger(__name__)
SCRAPE_LIMIT_SECONDS = 15


async def refresh_notices():
    """Fetch fresh notices and save them. Return an error message, or None."""
    try:
        items = await asyncio.wait_for(
            asyncio.to_thread(scrape_board_notices), timeout=SCRAPE_LIMIT_SECONDS
        )
        await asyncio.to_thread(save_notices, items)
    except (NoticeScrapeError, asyncio.TimeoutError, sqlite3.Error) as error:
        logger.warning("Board notices were not refreshed: %s", error)
        return "The board site could not be read just now, so the last saved list is shown."
    return None


@router.get("/notices")
async def notices_page(request: Request):
    """Show board notices; fall back to the last saved list when the site fails."""
    error = await refresh_notices()
    saved = await asyncio.to_thread(list_notices)
    context = page_data(request, user=_current_user(request), error=error)
    context["notices"] = saved
    context["fetched_at"] = saved[-1]["fetched_at"] if saved else None
    return templates.TemplateResponse(request, "notices/notices.html", context)
