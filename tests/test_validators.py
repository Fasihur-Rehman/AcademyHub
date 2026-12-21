"""Tests for input checks and timetable overlap."""

import pytest

from app.errors import ValidationError
from app.utils import times_overlap
from app.validators import check_email, check_level, check_mobile, check_password, check_role


def test_email_accepts_a_normal_address():
    """A simple address passes."""
    ok, message = check_email("student@example.com")
    assert ok is True
    assert message == ""


def test_email_rejects_a_missing_at_sign():
    """The message tells the person how a valid address looks."""
    ok, message = check_email("student.example.com")
    assert ok is False
    assert "student@example.com" in message


def test_mobile_stores_a_local_number():
    """An 03 number is kept as 11 digits."""
    ok, message = check_mobile("0300-1234567")
    assert ok is True
    assert message == "03001234567"


def test_mobile_converts_the_country_code():
    """+92 and 10 digits are stored as an 03 number."""
    ok, message = check_mobile("+923001234567")
    assert ok is True
    assert message == "03001234567"


def test_mobile_rejects_a_short_number():
    """A short number explains the two accepted forms."""
    ok, message = check_mobile("12345")
    assert ok is False
    assert "03XXXXXXXXX" in message


def test_password_requires_a_letter_and_a_digit():
    """Letters alone are not enough."""
    ok, message = check_password("abcdefgh")
    assert ok is False
    assert "letter and a digit" in message


def test_password_accepts_a_mixed_value():
    """Eight characters with a letter and a digit pass."""
    ok, message = check_password("academy1")
    assert ok is True
    assert message == ""


def test_role_and_level_use_the_fixed_values():
    """Unknown roles and levels are refused with the allowed list."""
    ok, message = check_role("parent")
    assert ok is False
    assert "student" in message
    ok, message = check_level("3rd Year")
    assert ok is False
    assert "1st Year" in message


def test_touching_class_times_do_not_overlap():
    """A class ending at 16:00 does not clash with one starting at 16:00."""
    clash = times_overlap("Mon,Wed", "15:00", "16:00", "Mon", "16:00", "17:00")
    assert clash is False


def test_shared_day_and_crossing_times_overlap():
    """Monday 15:00-16:30 clashes with Monday 16:00-17:00."""
    clash = times_overlap("Mon,Wed,Fri", "15:00", "16:30", "Mon", "16:00", "17:00")
    assert clash is True


def test_different_days_do_not_overlap():
    """The same clock time on different days is not a clash."""
    clash = times_overlap("Mon", "15:00", "16:30", "Tue", "15:00", "16:30")
    assert clash is False


def test_programs_and_documents_follow_the_fixed_rules():
    """A program must be one of the four, and a document must be a small PDF or image."""
    from app.validators import check_document, check_programs

    ok, message = check_programs(["Computer Science", "Arts"])
    assert ok is True
    assert message == "Computer Science, Arts"
    ok, message = check_programs(["History"])
    assert ok is False
    assert "Pre-Medical" in message
    ok, message = check_document("notes.txt", b"hello")
    assert ok is False
    assert "PDF" in message
    ok, message = check_document("proof.png", b"x" * (5 * 1024 * 1024 + 1))
    assert ok is False
    assert "5 MB" in message


def test_end_time_must_be_later_than_the_start():
    """A reversed range is rejected instead of being treated as a normal class."""
    with pytest.raises(ValidationError):
        times_overlap("Mon", "16:00", "15:00", "Mon", "15:00", "16:00")
