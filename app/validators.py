"""Checks that return (ok, message). A failed check explains how to fix the input."""

import os
import re

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLES = ("student", "academy_admin", "front_desk", "teacher", "platform_admin")
LEVELS = ("9th", "10th", "1st Year", "2nd Year")
PROGRAMS = ("Pre-Medical", "Engineering", "Computer Science", "Arts")
MOBILE_HINT = "Enter a mobile number as 03XXXXXXXXX or +92 followed by 10 digits."
PASSWORD_HINT = "Use at least 8 characters, including a letter and a digit."


def check_name(name):
    """Accept a non-empty name of at most 100 characters."""
    if name is None or not str(name).strip():
        return False, "Enter a name."
    clean = str(name).strip()
    if len(clean) > 100:
        return False, "Use a name of 100 characters or fewer."
    return True, ""


def check_email(email):
    """Accept an address that contains one @ and a dot in the domain."""
    if email is None or not str(email).strip():
        return False, "Enter an email address."
    clean = str(email).strip()
    if EMAIL_PATTERN.match(clean) is None:
        return False, "Enter a valid email address, such as student@example.com."
    return True, ""


def check_mobile(mobile):
    """Accept a Pakistani mobile and return it as 03XXXXXXXXX when valid."""
    if mobile is None or not str(mobile).strip():
        return False, MOBILE_HINT
    compact = re.sub(r"[\s-]", "", str(mobile))
    local = _local_mobile(compact)
    if local is None:
        return False, MOBILE_HINT
    return True, local


def _local_mobile(compact):
    """Turn +92 or 03 input into 03XXXXXXXXX, or return None."""
    if compact.startswith("+92") and len(compact) == 13 and compact[3:].isdigit():
        local = "0" + compact[3:]
    elif len(compact) == 11 and compact.isdigit():
        local = compact
    else:
        return None
    if not local.startswith("03"):
        return None
    return local


def check_password(password):
    """Accept a password of 8 or more characters with a letter and a digit."""
    if password is None or len(password) < 8:
        return False, PASSWORD_HINT
    has_letter = any(character.isalpha() for character in password)
    has_digit = any(character.isdigit() for character in password)
    if not has_letter or not has_digit:
        return False, PASSWORD_HINT
    return True, ""


def check_role(role):
    """Accept one of the five fixed AcademyHub roles."""
    if role not in ROLES:
        joined = ", ".join(ROLES)
        return False, f"Use one of these roles: {joined}."
    return True, ""


def check_staff_role(role):
    """Accept a teacher or a front desk account."""
    if role not in ("teacher", "front_desk"):
        return False, "Choose teacher or front desk."
    return True, ""


def check_level(level):
    """Accept an empty level or one of the four class levels."""
    if level is None or level == "":
        return True, ""
    if level not in LEVELS:
        joined = ", ".join(LEVELS)
        return False, f"Choose a level: {joined}."
    return True, ""


def check_required(value, label, limit):
    """Accept text and return the cleaned value when it fits the limit."""
    if value is None or not str(value).strip():
        return False, f"Enter the {label}."
    clean = str(value).strip()
    if len(clean) > limit:
        return False, f"Use a {label} of {limit} characters or fewer."
    return True, clean


def check_programs(programs):
    """Accept one or more programs from the fixed list."""
    items = _program_items(programs)
    if not items:
        return False, "Choose at least one program."
    unknown = [item for item in items if item not in PROGRAMS]
    if unknown:
        joined = ", ".join(PROGRAMS)
        return False, f"Choose programs from this list: {joined}."
    return True, ", ".join(items)


def check_document(filename, content):
    """Accept one PDF, JPG, or PNG of at most 5 MB."""
    if not filename or content is None:
        return False, "Attach one PDF, JPG, or PNG document."
    extension = os.path.splitext(str(filename))[1].lower()
    if extension not in (".pdf", ".jpg", ".jpeg", ".png"):
        return False, "Attach a PDF, JPG, or PNG file."
    if len(content) == 0:
        return False, "The document is empty. Attach the academy registration file."
    if len(content) > 5 * 1024 * 1024:
        return False, "The document must be 5 MB or smaller."
    return True, extension


def _program_items(programs):
    """Turn a string or a list into program names."""
    if programs is None:
        return []
    if isinstance(programs, str):
        return [part.strip() for part in programs.split(",") if part.strip()]
    return [str(part).strip() for part in programs if str(part).strip()]
