"""Course and batch services: browsing, course management, batch management."""

from app.database import get_connection, log_action
from app.errors import NotFoundError, ValidationError
from app.services.notifications import notify
from app.services.batch_rules import clean_batch, find_clash
from app.validators import LEVELS, PROGRAMS, check_required

BATCH_FIELDS = """
    batches.id, batches.name, batches.days, batches.start_time, batches.end_time,
    batches.start_date, batches.end_date, batches.capacity, batches.closed,
    batches.teacher_id, users.name AS teacher_name,
    courses.id AS course_id, courses.name AS course_name, courses.fee,
    courses.available, academies.id AS academy_id,
    academies.name AS academy_name, academies.status AS academy_status
"""
BATCH_JOINS = """
    FROM batches
    JOIN users ON users.id = batches.teacher_id
    JOIN courses ON courses.id = batches.course_id
    JOIN academies ON academies.id = courses.academy_id
"""
NO_BATCH = "Batch not found. Choose an existing batch."
NO_COURSE = "Course not found. Choose a course from your list."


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
        raise NotFoundError(NO_BATCH)
    return row["seats_left"]


def get_batch(batch_id):
    """Return one batch with teacher, course and academy details, or None."""
    connection = get_connection()
    try:
        row = connection.execute(
            f"SELECT {BATCH_FIELDS} {BATCH_JOINS} WHERE batches.id = ?",
            (batch_id,),
        ).fetchone()
    finally:
        connection.close()
    return None if row is None else dict(row)


def _search_filters(name, area, program, level):
    """Build the extra WHERE text and values for the academy search."""
    clause, values = "", []
    if name.strip():
        clause += " AND LOWER(name) LIKE ?"
        values.append("%" + name.strip().lower() + "%")
    if area.strip():
        clause += " AND LOWER(area) LIKE ?"
        values.append("%" + area.strip().lower() + "%")
    if program:
        clause += " AND programs LIKE ?"
        values.append("%" + program + "%")
    if level:
        clause += " AND id IN (SELECT academy_id FROM courses WHERE level = ? AND available = 1)"
        values.append(level)
    return clause, values


def search_academies(name="", area="", program="", level=""):
    """Return approved academies that match every filter given."""
    clause, values = _search_filters(name or "", area or "", program or "", level or "")
    connection = get_connection()
    try:
        rows = connection.execute(
            "SELECT id, name, area, city, programs, working_hours FROM academies "
            "WHERE status = 'approved'" + clause + " ORDER BY name",
            values,
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def get_academy(academy_id):
    """Return the public profile of an approved academy with its courses."""
    connection = get_connection()
    try:
        academy = connection.execute(
            """
            SELECT id, name, area, city, address, contact, email, programs,
                   description, working_hours, logo_path
            FROM academies WHERE id = ? AND status = 'approved'
            """,
            (academy_id,),
        ).fetchone()
        if academy is None:
            raise NotFoundError("That academy is not available. Browse the list to pick another.")
        courses = connection.execute(
            "SELECT id, name, program, level, fee, duration_weeks FROM courses "
            "WHERE academy_id = ? AND available = 1 ORDER BY name",
            (academy_id,),
        ).fetchall()
    finally:
        connection.close()
    profile = dict(academy)
    profile["courses"] = [dict(course) for course in courses]
    return profile


def _course_batches(connection, course_id):
    """Return open batches of a course with seats and teacher details."""
    rows = connection.execute(
        """
        SELECT batches.id, batches.name, batches.days, batches.start_time,
               batches.end_time, users.name AS teacher_name,
               academy_staff.qualification, academy_staff.subjects,
               academy_staff.experience
        FROM batches
        JOIN users ON users.id = batches.teacher_id
        JOIN courses ON courses.id = batches.course_id
        LEFT JOIN academy_staff ON academy_staff.user_id = batches.teacher_id
            AND academy_staff.academy_id = courses.academy_id
        WHERE batches.course_id = ? AND batches.closed = 0
        ORDER BY batches.start_date
        """,
        (course_id,),
    ).fetchall()
    batches = []
    for row in rows:
        batch = dict(row)
        batch["seats_left"] = seats_left(connection, row["id"])
        batches.append(batch)
    return batches


def get_course_details(course_id):
    """Return a public course with its batches, or raise NotFoundError."""
    connection = get_connection()
    try:
        course = connection.execute(
            """
            SELECT courses.id, courses.name, courses.description, courses.program,
                   courses.level, courses.fee, courses.duration_weeks,
                   academies.id AS academy_id, academies.name AS academy_name
            FROM courses JOIN academies ON academies.id = courses.academy_id
            WHERE courses.id = ? AND courses.available = 1
              AND academies.status = 'approved'
            """,
            (course_id,),
        ).fetchone()
        if course is None:
            raise NotFoundError("That course is no longer offered. Pick another from the list.")
        details = dict(course)
        details["batches"] = _course_batches(connection, course_id)
    finally:
        connection.close()
    return details


def _clean_course(data):
    """Check course fields and return clean values, or raise one message per problem."""
    problems, clean = [], {}
    for field, label, limit in (("name", "course name", 100), ("description", "description", 1000)):
        ok, value = check_required(data.get(field), label, limit)
        clean[field] = value
        if not ok:
            problems.append(value)
    for field, allowed, label in (("program", PROGRAMS, "program"), ("level", LEVELS, "level")):
        clean[field] = data.get(field, "")
        if clean[field] not in allowed:
            problems.append(f"Choose a {label}: {', '.join(allowed)}.")
    _check_number(data, "fee", "Enter the fee as a whole number of rupees above 0.", clean, problems)
    _check_number(data, "duration_weeks", "Enter the duration as a whole number of weeks above 0.", clean, problems)
    if problems:
        raise ValidationError(" ".join(problems))
    return clean


def _check_number(data, field, message, clean, problems):
    """Accept a whole number above zero."""
    text = str(data.get(field, "")).strip()
    if text.isdigit() and int(text) > 0:
        clean[field] = int(text)
    else:
        problems.append(message)


def _own_course(connection, academy_id, course_id):
    """Return the course row only if it belongs to this academy."""
    row = connection.execute(
        "SELECT id, name FROM courses WHERE id = ? AND academy_id = ?",
        (course_id, academy_id),
    ).fetchone()
    if row is None:
        raise NotFoundError(NO_COURSE)
    return row


def add_course(academy_id, data):
    """Save a new course for this academy and return its id."""
    clean = _clean_course(data)
    connection = get_connection()
    try:
        cursor = connection.execute(
            "INSERT INTO courses (academy_id, name, description, program, level, fee, duration_weeks) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (academy_id, clean["name"], clean["description"], clean["program"],
             clean["level"], clean["fee"], clean["duration_weeks"]),
        )
        log_action(connection, data.get("user_id"), "add_course", clean["name"])
        connection.commit()
        return cursor.lastrowid
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_course(academy_id, course_id, data):
    """Change a course that belongs to this academy."""
    clean = _clean_course(data)
    connection = get_connection()
    try:
        _own_course(connection, academy_id, course_id)
        connection.execute(
            "UPDATE courses SET name = ?, description = ?, program = ?, level = ?, "
            "fee = ?, duration_weeks = ? WHERE id = ?",
            (clean["name"], clean["description"], clean["program"], clean["level"],
             clean["fee"], clean["duration_weeks"], course_id),
        )
        log_action(connection, data.get("user_id"), "update_course", clean["name"])
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def remove_course(academy_id, course_id, user_id=None):
    """Hide a course that has enrollment history, otherwise delete it. Return which."""
    connection = get_connection()
    try:
        course = _own_course(connection, academy_id, course_id)
        history = connection.execute(
            "SELECT COUNT(*) AS total FROM enrollments JOIN batches "
            "ON batches.id = enrollments.batch_id WHERE batches.course_id = ?",
            (course_id,),
        ).fetchone()["total"]
        if history:
            connection.execute("UPDATE courses SET available = 0 WHERE id = ?", (course_id,))
            result = "hidden"
        else:
            connection.execute("DELETE FROM batches WHERE course_id = ?", (course_id,))
            connection.execute("DELETE FROM courses WHERE id = ?", (course_id,))
            result = "deleted"
        log_action(connection, user_id, "remove_course_" + result, course["name"])
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_academy_courses(academy_id):
    """Return every course of this academy, newest first."""
    connection = get_connection()
    try:
        rows = connection.execute(
            "SELECT id, name, program, level, fee, duration_weeks, available "
            "FROM courses WHERE academy_id = ? ORDER BY id DESC",
            (academy_id,),
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]


def list_academy_batches(academy_id):
    """Return every batch of this academy with its seats left."""
    connection = get_connection()
    try:
        rows = connection.execute(
            f"SELECT {BATCH_FIELDS} {BATCH_JOINS} WHERE academies.id = ? ORDER BY batches.id DESC",
            (academy_id,),
        ).fetchall()
        batches = []
        for row in rows:
            batch = dict(row)
            batch["seats_left"] = seats_left(connection, row["id"])
            batches.append(batch)
    finally:
        connection.close()
    return batches


def _save_batch(connection, sql, values, user_id, action, name):
    """Run one batch write and the audit row inside the open transaction."""
    cursor = connection.execute(sql, values)
    log_action(connection, user_id, action, name)
    return cursor.lastrowid


def add_batch(academy_id, data):
    """Save a new batch after every rule passes. Return its id."""
    from app.services.accounts import list_teachers
    teachers = list_teachers(academy_id)
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        clean = clean_batch(connection, academy_id, data, teachers)
        find_clash(connection, clean)
        batch_id = _save_batch(
            connection,
            "INSERT INTO batches (course_id, teacher_id, name, days, start_time, end_time, "
            "start_date, end_date, capacity) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (clean["course_id"], clean["teacher_id"], clean["name"], clean["days"],
             clean["start_time"], clean["end_time"], clean["start_date"],
             clean["end_date"], clean["capacity"]),
            data.get("user_id"), "add_batch", clean["name"],
        )
        connection.commit()
        return batch_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _own_batch(connection, academy_id, batch_id):
    """Return the batch row only if its course belongs to this academy."""
    row = connection.execute(
        "SELECT batches.* FROM batches JOIN courses ON courses.id = batches.course_id "
        "WHERE batches.id = ? AND courses.academy_id = ?",
        (batch_id, academy_id),
    ).fetchone()
    if row is None:
        raise NotFoundError(NO_BATCH)
    return row


def _timing_changed(old, clean):
    """Return True when days or times differ from the saved batch."""
    keys = ("days", "start_time", "end_time", "start_date", "end_date")
    return any(old[key] != clean[key] for key in keys)


def _student_ids(connection, batch_id):
    """Return ids of students holding a seat in this batch."""
    rows = connection.execute(
        "SELECT student_id FROM enrollments WHERE batch_id = ? "
        "AND status IN ('pending', 'active')",
        (batch_id,),
    ).fetchall()
    return [row["student_id"] for row in rows]


def _write_batch(connection, batch_id, clean):
    """Save the checked values of one batch."""
    connection.execute(
        "UPDATE batches SET course_id = ?, teacher_id = ?, name = ?, days = ?, "
        "start_time = ?, end_time = ?, start_date = ?, end_date = ?, capacity = ? "
        "WHERE id = ?",
        (clean["course_id"], clean["teacher_id"], clean["name"], clean["days"],
         clean["start_time"], clean["end_time"], clean["start_date"],
         clean["end_date"], clean["capacity"], batch_id),
    )


def update_batch(academy_id, batch_id, data):
    """Change a batch; notify its students after the save if the timing moved."""
    from app.services.accounts import list_teachers
    teachers = list_teachers(academy_id)
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        old = _own_batch(connection, academy_id, batch_id)
        clean = clean_batch(connection, academy_id, data, teachers, batch_id)
        find_clash(connection, clean, batch_id)
        _write_batch(connection, batch_id, clean)
        log_action(connection, data.get("user_id"), "update_batch", clean["name"])
        students = _student_ids(connection, batch_id) if _timing_changed(old, clean) else []
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    for student_id in students:
        notify(student_id, f"The timing of {clean['name']} changed: {clean['days']} "
                           f"{clean['start_time']}-{clean['end_time']}.")


def close_batch(academy_id, batch_id, user_id=None):
    """Stop new enrollments in a batch. Existing students stay."""
    connection = get_connection()
    try:
        batch = _own_batch(connection, academy_id, batch_id)
        connection.execute("UPDATE batches SET closed = 1 WHERE id = ?", (batch_id,))
        log_action(connection, user_id, "close_batch", batch["name"])
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
