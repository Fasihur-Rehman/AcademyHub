"""Paths, page templates, the clock, and timetable overlap checks."""

import datetime
import os
import sys

from fastapi.templating import Jinja2Templates

from app.errors import ValidationError


def project_root():
    """Return the bundled folder, or the folder that contains run.py."""
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_path(name):
    """Find a bundled file such as schema.sql or a template."""
    return os.path.join(project_root(), name)


def data_path(name):
    """Find a writable file, such as the database, next to the program."""
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = project_root()
    path = os.path.join(base, name)
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    return path


def current_time():
    """Return the local time as YYYY-MM-DD HH:MM:SS."""
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def page_data(request, user=None, message=None, error=None):
    """Build the values every template receives."""
    return {
        "request": request,
        "user": user,
        "message": message,
        "error": error,
    }


def times_overlap(days_a, start_a, end_a, days_b, start_b, end_b):
    """Return True when two classes share a day and their times cross.

    A class that ends at 16:00 does not overlap one that starts at 16:00.
    """
    shared_days = _day_set(days_a) & _day_set(days_b)
    if not shared_days:
        return False
    start_first = _minutes(start_a)
    end_first = _minutes(end_a)
    start_second = _minutes(start_b)
    end_second = _minutes(end_b)
    if end_first <= start_first or end_second <= start_second:
        raise ValidationError("The end time must be later than the start time.")
    return start_first < end_second and start_second < end_first


def _day_set(days):
    """Split a value such as Mon,Wed,Fri into a set of day names."""
    if days is None or not str(days).strip():
        raise ValidationError("Enter class days, for example Mon,Wed,Fri.")
    return {part.strip() for part in str(days).split(",") if part.strip()}


def _minutes(clock):
    """Turn HH:MM into minutes from midnight."""
    text = "" if clock is None else str(clock).strip()
    parts = text.split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValidationError("Enter times as HH:MM, for example 15:00.")
    hour = int(parts[0])
    minute = int(parts[1])
    if hour > 23 or minute > 59:
        raise ValidationError("Enter a real time from 00:00 to 23:59.")
    return hour * 60 + minute


templates = Jinja2Templates(directory=resource_path(os.path.join("app", "templates")))
