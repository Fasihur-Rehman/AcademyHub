"""Course and batch lookups. Haseeb replaces these stand-ins."""


def seats_left(connection, batch_id):
    """Return free seats for a batch. # TEMP until Haseeb replaces this."""
    _unused(connection, batch_id)
    return 10


def get_batch(batch_id):
    """Return one fixed batch with course and academy details. # TEMP"""
    return {
        "id": batch_id,
        "name": "Morning A",
        "days": "Mon,Wed,Fri",
        "start_time": "15:00",
        "end_time": "16:30",
        "start_date": "2026-01-05",
        "end_date": "2026-03-30",
        "capacity": 30,
        "closed": 0,
        "teacher_id": 1,
        "teacher_name": "Sample Teacher",
        "course_id": 1,
        "course_name": "Programming Fundamentals",
        "fee": 5000,
        "available": 1,
        "academy_id": 1,
        "academy_name": "City Academy",
        "academy_status": "approved",
    }


def _unused(connection, batch_id):
    """Keep the shared argument names until the real query is added."""
    return (connection, batch_id)
