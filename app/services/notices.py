"""Board notices: scrape the BISE Peshawar page, save the list, show the last saved copy."""

import sqlite3
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

from app.database import get_connection
from app.utils import current_time


NOTICES_URL = "https://bisep.edu.pk/page-10007.html"
REQUEST_TIMEOUT = 10
USER_AGENT = "AcademyHub student project notice reader/1.0"
SECTION_NAMES = ("SSC Notifications", "HSSC Notifications")
SECTION_BOUNDARIES = SECTION_NAMES + (
    "Grade-V Notifications",
    "Grade-VIII Notifications",
    "Miscellaneous Notifications",
)
MAX_NOTICES_PER_SECTION = 10


class NoticeScrapeError(Exception):
    """Raised when the notices page cannot be fetched or parsed."""


def _raise_fetch_error(error):
    """Raise a useful scraper error for a request failure."""
    if isinstance(error, requests.Timeout):
        raise NoticeScrapeError(
            "The BISE notices request timed out; try again later."
        ) from error
    if isinstance(error, requests.HTTPError):
        response = error.response
        status = response.status_code if response is not None else "unknown"
        raise NoticeScrapeError(
            f"The BISE notices page returned HTTP {status}; try again later."
        ) from error
    raise NoticeScrapeError(
        "The BISE notices page could not be reached; check the connection."
    ) from error


def fetch_notices_html(url=NOTICES_URL):
    """Fetch the notices page and report request or HTTP errors clearly."""
    try:
        response = requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        _raise_fetch_error(error)
    return response.text


def _embedded_url(href):
    """Return the full URL hidden inside a relative link like downloads/https://site/file."""
    for marker in ("https://", "http://"):
        position = href.find(marker, 1)
        if position > 0:
            return href[position:]
    return href


def _normalize_notice_link(href, base_url):
    """Resolve a notice URL, drop BISE's www prefix and encode spaces once."""
    parts = urlsplit(urljoin(base_url, _embedded_url(href)))
    if parts.scheme.lower() not in ("http", "https"):
        return None
    netloc = parts.netloc
    if (parts.hostname or "").lower() == "www.bisep.edu.pk":
        netloc = netloc[4:]
    path = quote(parts.path, safe="/%")
    return urlunsplit((parts.scheme, netloc, path, parts.query, parts.fragment))


def _make_notice(anchor, base_url, seen_links):
    """Return one valid, unique notice, or None when the anchor is unusable."""
    title = " ".join(anchor.get_text(" ", strip=True).split())
    href = anchor.get("href", "").strip()
    if not title or not href:
        return None
    try:
        link = _normalize_notice_link(href, base_url)
    except ValueError:
        return None
    if not link or link in seen_links:
        return None
    seen_links.add(link)
    return {"title": title, "link": link}


def _is_section_boundary(element):
    """Return whether an element starts any recognized notice section."""
    return element.get_text(" ", strip=True) in SECTION_BOUNDARIES


def _read_section_links(heading, base_url, seen_links):
    """Read up to ten unique HTTP(S) links from one section."""
    notices = []
    for element in heading.find_all_next(["big", "a"]):
        if element.name == "big" and _is_section_boundary(element):
            break
        if element.name == "a":
            notice = _make_notice(element, base_url, seen_links)
            if notice:
                notices.append(notice)
        if len(notices) == MAX_NOTICES_PER_SECTION:
            break
    return notices


def _find_section_headings(soup):
    """Find exactly one heading for each required notices section."""
    found = {name: [] for name in SECTION_NAMES}
    for heading in soup.find_all("big"):
        name = heading.get_text(" ", strip=True)
        if name in found:
            found[name].append(heading)
    for name, headings in found.items():
        if not headings:
            raise NoticeScrapeError(
                f"Missing BISE notices section: {name}; the page may have changed."
            )
        if len(headings) > 1:
            raise NoticeScrapeError(
                f"Repeated BISE notices section: {name}; the page may have changed."
            )
    return [(name, found[name][0]) for name in SECTION_NAMES]


def parse_board_notices(html, base_url=NOTICES_URL):
    """Parse up to ten unique notices from each required section."""
    soup = BeautifulSoup(html, "html.parser")
    sections = _find_section_headings(soup)
    notices = []
    seen_links = set()
    for name, heading in sections:
        section_notices = _read_section_links(heading, base_url, seen_links)
        if not section_notices:
            raise NoticeScrapeError(
                f"The {name} section has no usable notices; the page may have changed."
            )
        notices.extend(section_notices)
    return notices


def scrape_board_notices():
    """Fetch and parse the current BISE Peshawar SSC and HSSC notices."""
    return parse_board_notices(fetch_notices_html())


def save_notices(items):
    """Save new notices; a link that is already saved is skipped. Return how many were new."""
    connection = get_connection()
    try:
        saved = 0
        for item in items:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO notices (title, link, fetched_at) VALUES (?, ?, ?)",
                (item["title"], item["link"], current_time()),
            )
            saved += cursor.rowcount
        connection.commit()
        return saved
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_notices():
    """Return saved notices in the order they were first saved."""
    connection = get_connection()
    try:
        rows = connection.execute(
            "SELECT title, link, fetched_at FROM notices ORDER BY id"
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]
