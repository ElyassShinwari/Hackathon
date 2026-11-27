"""Admin check for booking overrides and rate edits."""

from dataclasses import dataclass


class PermissionDeniedError(Exception):
    """Raised when a non-admin attempts an admin action."""


@dataclass(frozen=True)
class User:
    """A person using the system."""

    name: str
    is_admin: bool = False


def require_admin(user: User) -> None:
    """Allow admins; raise PermissionDeniedError for everyone else."""
    if not user.is_admin:
        raise PermissionDeniedError(f"{user.name} is not an admin")
