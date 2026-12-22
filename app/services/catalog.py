"""Course and batch lookup services."""

import sqlite3

from app.database import get_connection
from app.errors import NotFoundError, ValidationError
from app.validators import LEVELS, PROGRAMS, check_required


def list_public_academies():
    """Return only approved academies for public browsing."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT id, name, area, city, programs, description
            FROM academies
            WHERE status = 'approved'
            ORDER BY name, id
            """
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def get_public_academy(academy_id):
    """Return an approved academy or treat it as not found."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT id, name, area, city, address, contact, email, programs,
                   description, working_hours
            FROM academies
            WHERE id = ? AND status = 'approved'
            """,
            (academy_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NotFoundError("Academy not found. Choose an approved academy.")
    return dict(row)


def list_public_courses(academy_id=None):
    """Return available courses belonging to approved academies."""
    connection = get_connection()
    try:
        query = """
            SELECT courses.id, courses.academy_id, courses.name,
                   courses.description, courses.program, courses.level,
                   courses.fee, courses.duration_weeks,
                   academies.name AS academy_name
            FROM courses
            JOIN academies ON academies.id = courses.academy_id
            WHERE academies.status = 'approved' AND courses.available = 1
        """
        parameters = ()
        if academy_id is not None:
            query += " AND academies.id = ?"
            parameters = (academy_id,)
        query += " ORDER BY courses.name, courses.id"
        rows = connection.execute(query, parameters).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def get_public_course(course_id):
    """Return an available course from an approved academy or not found."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT courses.id, courses.academy_id, courses.name,
                   courses.description, courses.program, courses.level,
                   courses.fee, courses.duration_weeks,
                   academies.name AS academy_name
            FROM courses
            JOIN academies ON academies.id = courses.academy_id
            WHERE courses.id = ?
                AND courses.available = 1
                AND academies.status = 'approved'
            """,
            (course_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise NotFoundError("Course not found. Choose an available course.")
    return dict(row)


def list_public_course_batches(course_id):
    """Return date-active batches for a publicly visible course."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT batches.id, batches.name, batches.days, batches.start_time,
                   batches.end_time, batches.start_date, batches.end_date,
                   batches.capacity, batches.closed,
                   users.name AS teacher_name,
                   MAX(0, batches.capacity - COUNT(enrollments.id)) AS seats_left
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            JOIN users ON users.id = batches.teacher_id
            LEFT JOIN enrollments
                ON enrollments.batch_id = batches.id
                AND enrollments.status IN ('pending', 'active')
            WHERE courses.id = ?
                AND courses.available = 1
                AND academies.status = 'approved'
                AND date(batches.end_date) >= date('now', 'localtime')
            GROUP BY batches.id, users.name
            ORDER BY batches.start_date, batches.start_time, batches.id
            """,
            (course_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def list_academy_courses(academy_id):
    """Return all courses owned by one academy for its management page."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT id, name, description, program, level, fee, duration_weeks, available
            FROM courses
            WHERE academy_id = ?
            ORDER BY name, id
            """,
            (academy_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def create_course(academy_id, name, description, program, level, fee, duration_weeks):
    """Validate and add one course to an academy."""
    clean = _clean_course(name, description, program, level, fee, duration_weeks)
    connection = get_connection()
    try:
        cursor = connection.execute(
            """
            INSERT INTO courses (
                academy_id, name, description, program, level, fee, duration_weeks
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                academy_id,
                clean["name"],
                clean["description"],
                clean["program"],
                clean["level"],
                clean["fee"],
                clean["duration_weeks"],
            ),
        )
        connection.commit()
        return cursor.lastrowid
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_course(
    academy_id, course_id, name, description, program, level, fee, duration_weeks
):
    """Validate and update a course owned by this academy."""
    clean = _clean_course(name, description, program, level, fee, duration_weeks)
    connection = get_connection()
    try:
        cursor = connection.execute(
            """
            UPDATE courses
            SET name = ?, description = ?, program = ?, level = ?, fee = ?,
                duration_weeks = ?
            WHERE id = ? AND academy_id = ?
            """,
            (
                clean["name"],
                clean["description"],
                clean["program"],
                clean["level"],
                clean["fee"],
                clean["duration_weeks"],
                course_id,
                academy_id,
            ),
        )
        if cursor.rowcount == 0:
            raise NotFoundError("Course not found in your academy. Choose one from your course list.")
        connection.commit()
    except (NotFoundError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()


def remove_course(academy_id, course_id):
    """Delete an empty course and its empty batches atomically."""
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        course = connection.execute(
            "SELECT id FROM courses WHERE id = ? AND academy_id = ?",
            (course_id, academy_id),
        ).fetchone()
        if course is None:
            raise NotFoundError("Course not found in your academy. Choose one from your course list.")
        enrollment = connection.execute(
            """
            SELECT enrollments.id
            FROM enrollments
            JOIN batches ON batches.id = enrollments.batch_id
            WHERE batches.course_id = ?
            LIMIT 1
            """,
            (course_id,),
        ).fetchone()
        if enrollment is not None:
            raise ValidationError(
                "This course has enrollments. Keep it and mark it unavailable instead."
            )
        connection.execute("DELETE FROM batches WHERE course_id = ?", (course_id,))
        connection.execute("DELETE FROM courses WHERE id = ?", (course_id,))
        connection.commit()
    except (NotFoundError, ValidationError, sqlite3.Error):
        connection.rollback()
        raise
    finally:
        connection.close()


def _clean_course(name, description, program, level, fee, duration_weeks):
    """Return normalized course fields or explain the first invalid field."""
    ok, clean_name = check_required(name, "course name", 100)
    if not ok:
        raise ValidationError(clean_name)
    ok, clean_description = check_required(description, "course description", 1000)
    if not ok:
        raise ValidationError(clean_description)
    if program not in PROGRAMS:
        raise ValidationError("Choose a valid program.")
    if level not in LEVELS:
        raise ValidationError("Choose a valid class level.")
    clean_fee = _course_integer(fee, "fee", minimum=0)
    clean_duration = _course_integer(duration_weeks, "duration", minimum=1)
    return {
        "name": clean_name,
        "description": clean_description,
        "program": program,
        "level": level,
        "fee": clean_fee,
        "duration_weeks": clean_duration,
    }


def _course_integer(value, label, minimum):
    """Parse a non-negative fee or a positive duration."""
    text = "" if value is None else str(value).strip()
    if not text.isascii() or not text.isdigit():
        raise ValidationError(f"Enter a whole-number {label}.")
    try:
        number = int(text)
    except (TypeError, ValueError):
        raise ValidationError(f"Enter a whole-number {label}.") from None
    if number < minimum:
        raise ValidationError(f"The {label} must be at least {minimum}.")
    return number


def seats_left(connection, batch_id):
    """Return capacity minus pending and active enrollments."""
    row = connection.execute(
        """
        SELECT batches.capacity - COUNT(enrollments.id) AS seats_left
        FROM batches
        LEFT JOIN enrollments
            ON enrollments.batch_id = batches.id
            AND enrollments.status IN ('pending', 'active')
        WHERE batches.id = ?
        GROUP BY batches.id, batches.capacity
        """,
        (batch_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("Batch not found. Choose an existing batch.")
    return row["seats_left"]


def get_batch(batch_id):
    """Return a batch with its teacher, course, and academy details."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT
                batches.id,
                batches.name,
                batches.days,
                batches.start_time,
                batches.end_time,
                batches.start_date,
                batches.end_date,
                batches.capacity,
                batches.closed,
                batches.teacher_id,
                users.name AS teacher_name,
                courses.id AS course_id,
                courses.name AS course_name,
                courses.fee,
                courses.available,
                academies.id AS academy_id,
                academies.name AS academy_name,
                academies.status AS academy_status
            FROM batches
            JOIN users ON users.id = batches.teacher_id
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            WHERE batches.id = ?
            """,
            (batch_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError("Batch not found. Choose an existing batch.")
        return dict(row)
    finally:
        connection.close()
