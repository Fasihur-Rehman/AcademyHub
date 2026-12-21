"""Insert one demo academy so the team can try the site.

The shared password comes from ACADEMYHUB_DEMO_PASSWORD. If that variable is
missing, the script asks for it. The password is never written into Git.
"""

import os
import sqlite3
import sys

from app.database import get_connection, init_db
from app.errors import ValidationError
from app.services.accounts import create_user
from app.validators import check_password

PLATFORM_EMAIL = "platform@academyhub.test"
ADMIN_EMAIL = "academy@academyhub.test"
TEACHER_EMAIL = "teacher@academyhub.test"
DESK_EMAIL = "desk@academyhub.test"
STUDENT_EMAIL = "student@academyhub.test"


def main():
    """Create the sample people, academy, course, and batch."""
    password = _demo_password()
    init_db()
    if _already_seeded():
        print("Demo data is already in the database. Nothing was changed.")
        return
    people = _create_people(password)
    _create_academy(people)
    print("Demo accounts are ready. They share the password you supplied.")
    print(f"Platform admin: {PLATFORM_EMAIL}")
    print(f"Academy admin: {ADMIN_EMAIL}")
    print(f"Teacher: {TEACHER_EMAIL}")
    print(f"Front desk: {DESK_EMAIL}")
    print(f"Student: {STUDENT_EMAIL}")


def _demo_password():
    """Read the demo password from the environment, or ask for it."""
    password = os.environ.get("ACADEMYHUB_DEMO_PASSWORD")
    if not password:
        password = input("Demo password for every sample account: ")
    ok, message = check_password(password)
    if not ok:
        raise SystemExit(message)
    return password


def _already_seeded():
    """Return True when the platform admin row is already present."""
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT id FROM users WHERE email = ?",
            (PLATFORM_EMAIL,),
        ).fetchone()
    finally:
        connection.close()
    return row is not None


def _create_people(password):
    """Create the five demo accounts and return their ids."""
    return {
        "platform": create_user("Platform Admin", PLATFORM_EMAIL, "03001111111", password, "platform_admin"),
        "admin": create_user("Academy Admin", ADMIN_EMAIL, "03002222222", password, "academy_admin"),
        "teacher": create_user("Ayesha Khan", TEACHER_EMAIL, "03003333333", password, "teacher"),
        "desk": create_user("Front Desk", DESK_EMAIL, "03004444444", password, "front_desk"),
        "student": create_user("Ali Rahman", STUDENT_EMAIL, "03005555555", password, "student", "1st Year"),
    }


def _create_academy(people):
    """Save the approved academy, staff, course, and batch in one transaction."""
    connection = get_connection()
    try:
        academy_id = _insert_academy(connection, people["admin"])
        _insert_staff(connection, academy_id, people)
        course_id = _insert_course(connection, academy_id)
        _insert_batch(connection, course_id, people["teacher"])
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def _insert_academy(connection, admin_id):
    """Insert the approved demo academy and return its id."""
    cursor = connection.execute(
        """
        INSERT INTO academies (
            admin_id, name, area, city, address, contact, email, programs,
            description, working_hours, status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved')
        """,
        (
            admin_id,
            "City Academy",
            "University Town",
            "Peshawar",
            "Jamrud Road, University Town, Peshawar",
            "0915700000",
            "office@cityacademy.test",
            "Computer Science",
            "A tuition center for intermediate computer science classes.",
            "Mon-Sat 14:00-20:00",
        ),
    )
    return cursor.lastrowid


def _insert_staff(connection, academy_id, people):
    """Link the teacher and the front desk user to the academy."""
    connection.execute(
        """
        INSERT INTO academy_staff (academy_id, user_id, qualification, subjects, experience)
        VALUES (?, ?, ?, ?, ?)
        """,
        (academy_id, people["teacher"], "BS Computer Science", "Programming", "3 years"),
    )
    connection.execute(
        """
        INSERT INTO academy_staff (academy_id, user_id, qualification, subjects, experience)
        VALUES (?, ?, ?, ?, ?)
        """,
        (academy_id, people["desk"], "", "", ""),
    )


def _insert_course(connection, academy_id):
    """Insert the demo course and return its id."""
    cursor = connection.execute(
        """
        INSERT INTO courses (
            academy_id, name, description, program, level, fee, duration_weeks, available
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 1)
        """,
        (
            academy_id,
            "Programming Fundamentals",
            "Introductory programming for first-year students.",
            "Computer Science",
            "1st Year",
            5000,
            12,
        ),
    )
    return cursor.lastrowid


def _insert_batch(connection, course_id, teacher_id):
    """Insert the demo batch taught by the sample teacher."""
    connection.execute(
        """
        INSERT INTO batches (
            course_id, teacher_id, name, days, start_time, end_time,
            start_date, end_date, capacity, closed
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (
            course_id,
            teacher_id,
            "Morning A",
            "Mon,Wed,Fri",
            "15:00",
            "16:30",
            "2026-01-05",
            "2026-03-30",
            30,
        ),
    )


if __name__ == "__main__":
    try:
        main()
    except ValidationError as error:
        print(str(error))
        sys.exit(1)
