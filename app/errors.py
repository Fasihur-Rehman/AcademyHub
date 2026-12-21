"""Errors shared by every AcademyHub module."""


class ValidationError(Exception):
    """The input cannot be saved. The message says what is wrong and how to fix it."""


class NotAllowedError(Exception):
    """The visitor may not do this action."""

    def __init__(self, message, logged_in=False):
        """Store whether a signed-in person hit a role limit."""
        super().__init__(message)
        self.logged_in = logged_in


class NotFoundError(Exception):
    """The record is missing. The message says what to do next."""


class PasswordChangeRequired(Exception):
    """The signed-in person must choose a new password before opening other pages."""
