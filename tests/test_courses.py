"""Tests for browsing, course management, and the public and academy pages."""

import pytest
from fastapi.testclient import TestClient

from app.errors import NotFoundError, ValidationError
from app.main import app
from app.services.accounts import create_user
from app.services.catalog import (add_course, get_academy, get_course_details, remove_course,
                                  search_academies, update_course)
from tests.catalog_helpers import (add_academy, add_batch, add_course as make_course, add_enrollment,
                                   add_teacher, database, run_sql, world)

__all__ = ["database"]

COURSE = {"name": "Biology", "description": "Cells", "program": "Pre-Medical",
          "level": "9th", "fee": "4500", "duration_weeks": "10"}


def test_search_shows_approved_only_and_ignores_case(database):
    world()
    add_academy("Hidden Academy", status="pending")
    names = [row["name"] for row in search_academies(name="CITY")]
    assert names == ["City Academy"]
    assert search_academies(name="hidden") == []


def test_search_filters_work_together(database):
    ids = world()
    add_academy("Uni Prep", programs="Arts", area="University Town")
    assert [r["name"] for r in search_academies(program="Arts")] == ["City Academy", "Uni Prep"]
    assert [r["name"] for r in search_academies(area="hayat", program="Arts")] == ["City Academy"]
    assert [r["name"] for r in search_academies(level="1st Year")] == ["City Academy"]
    assert search_academies(level="9th") == []
    assert ids


def test_get_academy_profile_and_unapproved_is_hidden(database):
    ids = world()
    profile = get_academy(ids["academy"])
    assert profile["courses"][0]["name"] == "Physics"
    assert "document_path" not in profile
    pending, _ = add_academy("Waiting", status="pending")
    with pytest.raises(NotFoundError):
        get_academy(pending)


def test_course_details_show_seats_teacher_and_hide_closed_batches(database):
    ids = world(capacity=1)
    add_enrollment(ids["batch"], "active")
    run_sql("UPDATE batches SET closed = 1 WHERE id = ?", (add_batch(ids["course"], ids["teacher"], name="Shut", days="Fri"),))
    details = get_course_details(ids["course"])
    assert [b["name"] for b in details["batches"]] == ["Morning"]
    assert details["batches"][0]["seats_left"] == 0
    assert details["batches"][0]["qualification"] == "MSc Physics"


def test_course_details_hide_removed_and_unapproved(database):
    ids = world()
    run_sql("UPDATE courses SET available = 0 WHERE id = ?", (ids["course"],))
    with pytest.raises(NotFoundError, match="no longer offered"):
        get_course_details(ids["course"])
    pending, _ = add_academy("Waiting", status="pending")
    hidden_course = make_course(pending, "Secret")
    with pytest.raises(NotFoundError):
        get_course_details(hidden_course)


def test_add_and_update_course(database):
    ids = world()
    course_id = add_course(ids["academy"], dict(COURSE, user_id=ids["admin"]))
    update_course(ids["academy"], course_id, dict(COURSE, name="Biology 2", fee="5000"))
    assert get_course_details(course_id)["name"] == "Biology 2"
    assert get_course_details(course_id)["fee"] == 5000


def test_course_validation_gives_one_message_per_problem(database):
    ids = world()
    bad = {"name": "", "description": "x", "program": "Cooking", "level": "9th", "fee": "-5", "duration_weeks": "0"}
    with pytest.raises(ValidationError) as caught:
        add_course(ids["academy"], bad)
    text = str(caught.value)
    assert "course name" in text and "Choose a program" in text
    assert "fee" in text and "duration" in text


def test_update_and_remove_refuse_another_academys_course(database):
    ids = world()
    other, _ = add_academy("Other Academy")
    with pytest.raises(NotFoundError):
        update_course(other, ids["course"], COURSE)
    with pytest.raises(NotFoundError):
        remove_course(other, ids["course"])


def test_remove_course_with_history_hides_it(database):
    ids = world()
    add_enrollment(ids["batch"], "cancelled")
    assert remove_course(ids["academy"], ids["course"]) == "hidden"
    assert [c["name"] for c in get_academy(ids["academy"])["courses"]] == []


def test_remove_course_without_history_deletes_batches_too(database):
    ids = world()
    assert remove_course(ids["academy"], ids["course"]) == "deleted"
    with pytest.raises(NotFoundError):
        get_course_details(ids["course"])


@pytest.fixture
def client(database):
    return TestClient(app)


def test_public_pages_and_api_show_public_data_only(client):
    ids = world()
    add_academy("Hidden Academy", status="pending")
    assert "City Academy" in client.get("/academies?name=city").text
    assert "No academies match" in client.get("/academies?name=zzz").text
    api = client.get("/api/academies").json()
    assert [row["name"] for row in api] == ["City Academy"]
    assert "document_path" not in api[0] and "admin_id" not in api[0]
    course = client.get(f"/api/courses/{ids['course']}").json()
    assert course["batches"][0]["name"] == "Morning"
    assert client.get("/academies/999").status_code == 404
    assert client.get("/api/courses/999").status_code == 404


def test_removed_course_page_returns_to_the_list_with_a_message(client):
    world()
    page = client.get("/courses/999")
    assert "no longer offered" in page.text and "City Academy" in page.text


def test_protected_pages_send_visitors_to_login(client):
    for address in ("/academy/courses", "/academy/batches", "/teacher/classes", "/timetable",
                    "/frontdesk/class-lists"):
        response = client.get(address, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/login"


def _login(client, email, password="academy1"):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


def test_academy_admin_manages_courses_and_batches_through_the_pages(client):
    ids = world()
    create_user("Boss", "boss@x.test", "03001234567", "academy1", "academy_admin")
    run_sql("UPDATE academies SET admin_id = (SELECT id FROM users WHERE email = 'boss@x.test') WHERE id = ?", (ids["academy"],))
    assert _login(client, "boss@x.test").status_code == 303
    assert "Physics" in client.get("/academy/courses").text
    posted = client.post("/academy/courses", data=COURSE, follow_redirects=False)
    assert posted.status_code == 303
    bad = client.post("/academy/courses", data=dict(COURSE, fee="abc"))
    assert "whole number" in bad.text
    assert "Morning" in client.get("/academy/batches").text
    assert "Remove Physics" in client.get(f"/academy/courses/{ids['course']}/remove").text
    other, _ = add_academy("Other Academy")
    foreign = make_course(other, "Foreign")
    assert client.get(f"/academy/courses/{foreign}").status_code == 404


def test_unapproved_academy_admin_is_blocked_from_management(client):
    pending, _ = add_academy("Waiting", status="pending")
    create_user("Late", "late@x.test", "03001234568", "academy1", "academy_admin")
    run_sql("UPDATE academies SET admin_id = (SELECT id FROM users WHERE email = 'late@x.test') WHERE id = ?", (pending,))
    _login(client, "late@x.test")
    assert client.get("/academy/courses").status_code == 403
    assert client.post("/academy/courses", data=COURSE).status_code == 403
