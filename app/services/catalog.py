"""Course and batch lookup services."""

from app.database import get_connection
from app.errors import NotFoundError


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
