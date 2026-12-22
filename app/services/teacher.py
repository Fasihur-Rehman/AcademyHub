"""Teacher schedule services."""

from app.database import get_connection


def get_teacher_batches(teacher_id):
    """Return this teacher's batches whose end date is today or later."""
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT
                batches.id AS batch_id,
                academies.id AS academy_id,
                academies.name AS academy_name,
                courses.name AS course_name,
                batches.name AS batch_name,
                batches.days,
                batches.start_time,
                batches.end_time
            FROM batches
            JOIN courses ON courses.id = batches.course_id
            JOIN academies ON academies.id = courses.academy_id
            WHERE batches.teacher_id = ?
                AND date(batches.end_date) >= date('now', 'localtime')
            ORDER BY batches.start_date, batches.start_time, batches.id
            """,
            (teacher_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]
