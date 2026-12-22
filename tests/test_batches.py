"""Tests for seats, batch lookup, batch management and teacher classes."""

import pytest

from app.database import get_connection
from app.errors import NotAllowedError, NotFoundError, ValidationError
from app.services import catalog
from app.services.catalog import add_batch, close_batch, get_batch, seats_left, update_batch
from app.services.teacher import get_class_details, get_teacher_batches, group_by_day
from tests.catalog_helpers import (add_academy, add_batch as make_batch, add_course, add_enrollment,
                                   add_teacher, batch_form, database, run_sql, world)

__all__ = ["database"]


def _seats(batch_id):
    """Read seats_left with its own connection."""
    connection = get_connection()
    try:
        return seats_left(connection, batch_id)
    finally:
        connection.close()


def test_seats_count_pending_and_active_not_cancelled(database):
    ids = world(capacity=4)
    for status in ("pending", "active", "cancelled"):
        add_enrollment(ids["batch"], status)
    assert _seats(ids["batch"]) == 2


def test_seats_full_batch_is_zero_and_missing_batch_raises(database):
    ids = world(capacity=1)
    add_enrollment(ids["batch"], "active")
    assert _seats(ids["batch"]) == 0
    with pytest.raises(NotFoundError):
        _seats(999)


def test_get_batch_returns_contract_fields_or_none(database):
    ids = world()
    batch = get_batch(ids["batch"])
    assert batch["teacher_name"] == "Teacher One"
    assert batch["academy_status"] == "approved"
    assert "password_hash" not in batch
    assert get_batch(999) is None


def test_add_batch_saves_and_audits(database):
    ids = world()
    batch_id = add_batch(ids["academy"], batch_form(ids, user_id=ids["admin"]))
    assert get_batch(batch_id)["name"] == "Evening"
    connection = get_connection()
    try:
        assert connection.execute("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'add_batch'").fetchone()["n"] == 1
    finally:
        connection.close()


@pytest.mark.parametrize("changes, text", [
    ({"days": "Funday"}, "class days"),
    ({"start_time": "25:00"}, "HH:MM"),
    ({"end_time": "16:00", "start_time": "17:00"}, "end time must be later"),
    ({"end_date": "2025-01-01"}, "end date cannot be before"),
    ({"capacity": "0"}, "1 to 500"),
    ({"capacity": "501"}, "1 to 500"),
    ({"name": " "}, "batch name"),
])
def test_add_batch_rejects_bad_input(database, changes, text):
    ids = world()
    with pytest.raises(ValidationError, match=text):
        add_batch(ids["academy"], batch_form(ids, **changes))


def test_add_batch_rejects_teacher_clash_and_names_the_batch(database):
    ids = world()
    with pytest.raises(ValidationError, match="Physics - Morning"):
        add_batch(ids["academy"], batch_form(ids, days="Mon", start_time="15:30", end_time="16:30"))


def test_touching_times_different_days_and_dates_do_not_clash(database):
    ids = world()
    add_batch(ids["academy"], batch_form(ids, days="Mon", start_time="16:00", end_time="17:00"))
    add_batch(ids["academy"], batch_form(ids, name="Other days", days="Tue"))
    late = batch_form(ids, name="Next year", days="Mon", start_time="15:00", end_time="16:00",
                      start_date="2100-01-01", end_date="2100-06-01")
    add_batch(ids["academy"], late)


def test_clash_is_checked_across_academies(database):
    ids = world()
    other_academy, _ = add_academy("Other Academy")
    other_course = add_course(other_academy, "Chemistry")
    run_sql("INSERT INTO academy_staff (academy_id, user_id) VALUES (?, ?)", (other_academy, ids["teacher"]))
    form = {"course_id": other_course, "teacher_id": ids["teacher"], "name": "Clash", "days": "Mon",
            "start_time": "15:00", "end_time": "16:00", "start_date": "2026-01-01",
            "end_date": "2026-12-31", "capacity": "5"}
    with pytest.raises(ValidationError, match="already teaches"):
        add_batch(other_academy, form)


def test_add_batch_rejects_other_academys_course_and_teacher(database):
    ids = world()
    other_academy, _ = add_academy("Other Academy")
    other_teacher = add_teacher(other_academy, "Other Teacher")
    with pytest.raises(ValidationError, match="your academy's courses"):
        add_batch(other_academy, batch_form(ids, teacher_id=other_teacher))
    with pytest.raises(ValidationError, match="teacher from your academy"):
        add_batch(ids["academy"], batch_form(ids, teacher_id=other_teacher))


def test_update_batch_ignores_itself_and_blocks_low_capacity(database):
    ids = world(capacity=3)
    add_enrollment(ids["batch"], "pending")
    add_enrollment(ids["batch"], "active")
    form = batch_form(ids, name="Morning", days="Mon,Wed", start_time="15:00", end_time="16:00", capacity="5")
    update_batch(ids["academy"], ids["batch"], form)
    assert get_batch(ids["batch"])["capacity"] == 5
    with pytest.raises(ValidationError, match="below the 2"):
        update_batch(ids["academy"], ids["batch"], dict(form, capacity="1"))


def test_update_batch_notifies_students_after_the_save(database, monkeypatch):
    ids = world()
    add_enrollment(ids["batch"], "active")
    seen = []

    def fake_notify(user_id, message):
        seen.append((user_id, message, get_batch(ids["batch"])["start_time"]))

    monkeypatch.setattr(catalog, "notify", fake_notify)
    update_batch(ids["academy"], ids["batch"], batch_form(ids, name="Morning", days="Mon,Wed",
                                                           start_time="10:00", end_time="11:00"))
    assert len(seen) == 1 and seen[0][2] == "10:00"
    seen.clear()
    update_batch(ids["academy"], ids["batch"], batch_form(ids, name="Renamed", days="Mon,Wed",
                                                           start_time="10:00", end_time="11:00"))
    assert seen == []


def test_update_and_close_refuse_another_academys_batch(database):
    ids = world()
    other_academy, _ = add_academy("Other Academy")
    with pytest.raises(NotFoundError):
        update_batch(other_academy, ids["batch"], batch_form(ids))
    with pytest.raises(NotFoundError):
        close_batch(other_academy, ids["batch"])


def test_close_batch_keeps_students(database):
    ids = world()
    add_enrollment(ids["batch"], "active")
    close_batch(ids["academy"], ids["batch"], ids["admin"])
    assert get_batch(ids["batch"])["closed"] == 1
    assert _seats(ids["batch"]) == 2


def test_teacher_batches_only_current_and_own(database):
    ids = world()
    run_sql("UPDATE batches SET end_date = '2020-01-01' WHERE id = ?",
            (make_batch(ids["course"], ids["teacher"], name="Old", days="Fri"),))
    other = add_teacher(ids["academy"], "Second Teacher")
    make_batch(ids["course"], other, name="Theirs", days="Sat")
    mine = get_teacher_batches(ids["teacher"])
    assert [row["batch_name"] for row in mine] == ["Morning"]
    assert get_teacher_batches(None) == []
    assert set(mine[0]) == {"batch_id", "academy_id", "academy_name", "course_name",
                            "batch_name", "days", "start_time", "end_time"}


def test_class_details_refuse_other_teachers_and_show_active_only(database, monkeypatch):
    ids = world()
    rows = [{"name": "A", "status": "active"}, {"name": "B", "status": "pending"}]
    monkeypatch.setattr("app.services.teacher.list_batch_students", lambda batch_id: rows)
    assert [s["name"] for s in get_class_details(ids["teacher"], ids["batch"])["students"]] == ["A"]
    with pytest.raises(NotAllowedError):
        get_class_details(12345, ids["batch"])


def test_group_by_day_lists_active_rows_in_time_order():
    rows = [
        {"status": "active", "days": "Mon,Wed", "start_time": "16:00"},
        {"status": "active", "days": "Mon", "start_time": "09:00"},
        {"status": "pending", "days": "Tue", "start_time": "10:00"},
    ]
    week = group_by_day(rows)
    assert list(week) == ["Mon", "Wed"]
    assert [row["start_time"] for row in week["Mon"]] == ["09:00", "16:00"]
