import pytest

from roombook.permissions import PermissionDeniedError, User, require_admin


def test_admin_is_allowed():
    assert require_admin(User("Lindqvist", is_admin=True)) is None


def test_non_admin_is_refused():
    with pytest.raises(PermissionDeniedError):
        require_admin(User("Berg"))


def test_users_are_not_admins_by_default():
    assert User("Berg").is_admin is False
