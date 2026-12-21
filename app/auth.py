"""Session checks shared by every protected page."""

import datetime

from app.database import get_connection
from app.errors import NotAllowedError, PasswordChangeRequired
from app.utils import current_time

IDLE_MINUTES = 30
SIGN_IN = "Log in to open this page."
OPEN_DURING_PASSWORD_CHANGE = {"/change-password", "/logout"}


def require_role(request, *roles):
    """Return the signed-in user, or raise NotAllowedError."""
    user_id = request.session.get("user_id")
    if user_id is None or _session_expired(request):
        request.session.clear()
        raise NotAllowedError(SIGN_IN, logged_in=False)
    user = _load_user(user_id, request.session.get("session_version"))
    if user is None:
        request.session.clear()
        raise NotAllowedError("Log in again. This session is no longer valid.", logged_in=False)
    if roles and user["role"] not in roles:
        allowed = ", ".join(roles)
        raise NotAllowedError(
            f"This page is for these roles: {allowed}. Use an account that has access.",
            logged_in=True,
        )
    public = _public_user(user)
    _demand_password_change(request, public)
    request.session["last_seen"] = current_time()
    return public


def get_academy_id(user):
    """Return the academy id for an academy admin or a front desk user."""
    if user is None or user.get("role") not in ("academy_admin", "front_desk"):
        raise NotAllowedError(
            "Open this page with an academy admin or front desk account.",
            logged_in=user is not None,
        )
    academy_id = _academy_for(user)
    if academy_id is None:
        raise NotAllowedError(
            "This account is not linked to an academy. Ask a platform admin to finish the registration.",
            logged_in=True,
        )
    return academy_id


def require_approved_academy(user):
    """Return the academy id only when that academy is approved."""
    academy_id = get_academy_id(user)
    if _academy_status(academy_id) != "approved":
        raise NotAllowedError(
            "This academy is not approved yet. Wait for a platform admin before managing it.",
            logged_in=True,
        )
    return academy_id


def _academy_status(academy_id):
    """Read one academy status."""
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT status FROM academies WHERE id = ?",
            (academy_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    return row["status"]


def _demand_password_change(request, user):
    """Block every page except password change and logout."""
    if not user["must_change_password"]:
        return
    if _request_path(request) in OPEN_DURING_PASSWORD_CHANGE:
        return
    raise PasswordChangeRequired("Choose a new password before opening other pages.")


def _request_path(request):
    """Return the page address, or an empty string for a test stand-in."""
    url = getattr(request, "url", None)
    if url is None:
        return ""
    return getattr(url, "path", "")


def _session_expired(request):
    """Return True when the visitor has been idle for more than 30 minutes."""
    seen = request.session.get("last_seen")
    if not seen:
        return True
    try:
        last = datetime.datetime.strptime(seen, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return True
    limit = datetime.timedelta(minutes=IDLE_MINUTES)
    return datetime.datetime.now() - last > limit


def _load_user(user_id, session_version):
    """Load an active user whose session version still matches."""
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT id, name, email, role, must_change_password, session_version, status
            FROM users
            WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None or session_version is None:
        return None
    if row["session_version"] != session_version or row["status"] != "active":
        return None
    return row


def _public_user(row):
    """Return only the fields the shared contract exposes."""
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "must_change_password": row["must_change_password"],
    }


def _academy_for(user):
    """Look up the academy linked to this admin or front desk user."""
    connection = get_connection()
    try:
        if user["role"] == "academy_admin":
            row = connection.execute(
                "SELECT id AS academy_id FROM academies WHERE admin_id = ?",
                (user["id"],),
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT academy_id FROM academy_staff WHERE user_id = ?",
                (user["id"],),
            ).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    return row["academy_id"]
