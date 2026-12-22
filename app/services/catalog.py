"""Course and batch lookup services."""

from app.database import get_connection
from app.errors import NotFoundError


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
