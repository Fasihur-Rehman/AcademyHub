"""Teacher schedules. Haseeb replaces this stand-in."""


def get_teacher_batches(teacher_id):
    """Return one fixed class list. # TEMP until Haseeb replaces this."""
    if teacher_id is None:
        return []
    return [
        {
            "batch_id": 1,
            "academy_id": 1,
            "academy_name": "City Academy",
            "course_name": "Programming Fundamentals",
            "batch_name": "Morning A",
            "days": "Mon,Wed,Fri",
            "start_time": "15:00",
            "end_time": "16:30",
        }
    ]
