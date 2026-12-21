"""Payment records. Khizer replaces these stand-ins."""


def record_payment(enrollment_id, amount, method, staff_id=None, reference=None):
    """Return a fixed receipt id. # TEMP until Khizer replaces this."""
    _unused(enrollment_id, amount, method, staff_id, reference)
    return 1


def save_payment_attempt(enrollment_id, amount, method, status, reference):
    """Return a fixed payment id for a declined or unconfirmed try. # TEMP"""
    _unused(enrollment_id, amount, method, status, reference)
    return 1


def _unused(enrollment_id, amount, method, staff_id, reference):
    """Keep the shared argument names until the real queries are added."""
    return (enrollment_id, amount, method, staff_id, reference)
