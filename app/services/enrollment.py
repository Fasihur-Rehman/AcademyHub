"""Enrollment rules. Khizer replaces these stand-ins."""


def create_enrollment(student_id, batch_id):
    """Return a fixed enrollment id. # TEMP until Khizer replaces this."""
    _unused(student_id, batch_id)
    return 1


def expire_old_holds(connection):
    """Return how many holds were cancelled. The caller commits. # TEMP"""
    _unused(connection, None)
    return 0


def list_student_enrollments(student_id):
    """Return one fixed enrollment. # TEMP until Khizer replaces this."""
    if student_id is None:
        return []
    return [
        {
            "enrollment_id": 1,
            "status": "pending",
            "payment_status": "none",
            "created_at": "2026-01-05 09:00:00",
            "batch_id": 1,
            "batch_name": "Morning A",
            "days": "Mon,Wed,Fri",
            "start_time": "15:00",
            "end_time": "16:30",
            "course_name": "Programming Fundamentals",
            "academy_name": "City Academy",
            "teacher_name": "Sample Teacher",
            "fee": 5000,
        }
    ]


def list_batch_students(batch_id):
    """Return one fixed student row. # TEMP until Khizer replaces this."""
    _unused(batch_id, None)
    return [
        {
            "enrollment_id": 1,
            "student_id": 1,
            "name": "Sample Student",
            "mobile": "03001234567",
            "status": "pending",
            "payment_status": "none",
        }
    ]


def _unused(first, second):
    """Keep the shared argument names until the real queries are added."""
    return (first, second)
