"""Tests for the board notices scraper, saved list and page. No internet is used."""

from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient

from app.main import app
from app.services import notices
from tests.catalog_helpers import database

__all__ = ["database"]

SAMPLE = Path(__file__).with_name("fixtures") / "bisep_notices_sample.html"


def read_sample():
    return SAMPLE.read_text(encoding="utf-8")


def make_page(ssc_links, hssc_links):
    def section(title, links):
        rows = "".join(f'<tr><td><a href="{href}">{label}</a></td></tr>' for label, href in links)
        return f"<p><big>{title}</big></p><table>{rows}</table>"
    return section("SSC Notifications", ssc_links) + section("HSSC Notifications", hssc_links)


def test_real_page_gives_ten_notices_per_section():
    items = notices.parse_board_notices(read_sample())
    assert len(items) == 20
    assert all("/downloads/ssc/" in item["link"] for item in items[:10])
    assert all("/downloads/hssc/" in item["link"] for item in items[10:])
    assert all(" " not in item["link"] and "www." not in item["link"] for item in items)


def test_links_are_absolute_encoded_and_titles_cleaned():
    html = make_page([("A   spaced  title", "/files/a b.pdf")], [("H", "hssc.pdf")])
    items = notices.parse_board_notices(html)
    assert items[0] == {"title": "A spaced title", "link": "https://bisep.edu.pk/files/a%20b.pdf"}
    assert items[1]["link"] == "https://bisep.edu.pk/hssc.pdf"


def test_absolute_url_pasted_inside_a_relative_link_is_repaired():
    html = make_page([("Odd", "downloads/ssc/https://www.bisep.edu.pk/downloads/ssc/File%20One.pdf")], [("H", "/h.pdf")])
    assert notices.parse_board_notices(html)[0]["link"] == "https://bisep.edu.pk/downloads/ssc/File%20One.pdf"


def test_encoded_and_raw_space_links_count_once():
    html = make_page([("One", "/a%20b.pdf"), ("Two", "/a b.pdf")], [("H", "/h.pdf")])
    assert [item["title"] for item in notices.parse_board_notices(html)] == ["One", "H"]


def test_www_and_bare_domain_are_duplicates():
    html = make_page([("First", "https://www.bisep.edu.pk/s.pdf")],
                     [("Dup", "https://bisep.edu.pk/s.pdf"), ("Unique", "https://bisep.edu.pk/u.pdf")])
    assert [item["title"] for item in notices.parse_board_notices(html)] == ["First", "Unique"]


def test_bad_links_and_empty_titles_are_skipped():
    html = make_page([("Js", "javascript:void(0)"), ("Bad", "http://[invalid"), (" ", "/x.pdf"), ("Ok", "/ok.pdf")],
                     [("H", "/h.pdf")])
    assert [item["title"] for item in notices.parse_board_notices(html)] == ["Ok", "H"]


def test_each_section_is_limited_to_ten():
    ssc = [(f"S{n}", f"/s{n}.pdf") for n in range(12)]
    hssc = [(f"H{n}", f"/h{n}.pdf") for n in range(12)]
    assert len(notices.parse_board_notices(make_page(ssc, hssc))) == 20


@pytest.mark.parametrize("html, text", [
    ("<big>SSC Notifications</big><a href='/a.pdf'>A</a>", "Missing"),
    ("<big>SSC Notifications</big><a href='/a'>A</a><big>SSC Notifications</big><big>HSSC Notifications</big><a href='/b'>B</a>", "Repeated"),
    (make_page([], [("H", "/h.pdf")]), "no usable"),
])
def test_page_changes_raise_a_clear_error(html, text):
    with pytest.raises(notices.NoticeScrapeError, match=text):
        notices.parse_board_notices(html)


def test_fetch_errors_are_reported_clearly(monkeypatch):
    for error, text in ((requests.Timeout("slow"), "timed out"), (requests.ConnectionError("off"), "could not be reached")):
        def fail(*args, **kwargs):
            raise error
        monkeypatch.setattr(notices.requests, "get", fail)
        with pytest.raises(notices.NoticeScrapeError, match=text):
            notices.scrape_board_notices()


def test_http_error_status_is_reported(monkeypatch):
    response = requests.Response()
    response.status_code = 503
    monkeypatch.setattr(notices.requests, "get", lambda url, headers, timeout: response)
    with pytest.raises(notices.NoticeScrapeError, match="HTTP 503"):
        notices.scrape_board_notices()


def test_successful_fetch_uses_timeout_and_user_agent(monkeypatch):
    response = requests.Response()
    response.status_code = 200
    response._content = read_sample().encode("utf-8")
    response.encoding = "utf-8"
    calls = []

    def get(url, headers, timeout):
        calls.append((url, headers["User-Agent"], timeout))
        return response

    monkeypatch.setattr(notices.requests, "get", get)
    assert len(notices.scrape_board_notices()) == 20
    assert calls == [(notices.NOTICES_URL, notices.USER_AGENT, notices.REQUEST_TIMEOUT)]


def test_save_notices_skips_duplicate_links(database):
    items = [{"title": "A", "link": "https://bisep.edu.pk/a.pdf"}]
    assert notices.save_notices(items) == 1
    assert notices.save_notices(items + [{"title": "B", "link": "https://bisep.edu.pk/b.pdf"}]) == 1
    assert [row["title"] for row in notices.list_notices()] == ["A", "B"]


def test_page_shows_fresh_list_then_falls_back_to_saved(database, monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr("app.routes.notices.scrape_board_notices",
                        lambda: [{"title": "Fresh notice", "link": "https://bisep.edu.pk/f.pdf"}])
    assert "Fresh notice" in client.get("/notices").text

    def broken():
        raise notices.NoticeScrapeError("site changed")

    monkeypatch.setattr("app.routes.notices.scrape_board_notices", broken)
    page = client.get("/notices").text
    assert "Fresh notice" in page and "last saved list" in page and "Last saved:" in page
