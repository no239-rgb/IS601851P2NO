"""
Tests for B4: the password change schema's current_password is checked against the
stored hash (like the login password, #17), so it only has to be filled in. It used
to require 8 characters, which repeated registration's rule: a short current password
was refused by the schema with "at least 8 characters" instead of being checked and
found wrong. The upper limit stays as a guard against oversized requests. The schema
is not routed yet; the future password change feature uses it.
"""
import pytest
from pydantic import ValidationError

from app.schemas.user import PasswordUpdate

NEW = "NewPass123!"


def update(current: str) -> PasswordUpdate:
    return PasswordUpdate(current_password=current, new_password=NEW,
                          confirm_new_password=NEW)


@pytest.mark.parametrize("current", ["x", "Short1!"], ids=["1", "7"])
def test_short_current_password_is_accepted_by_the_schema(current):
    assert update(current).current_password == current


def test_empty_current_password_is_refused():
    with pytest.raises(ValidationError) as error:
        update("")
    assert [e["loc"][-1] for e in error.value.errors()] == ["current_password"]


def test_oversized_current_password_is_refused():
    with pytest.raises(ValidationError) as error:
        update("x" * 129)
    assert [(e["loc"][-1], e["msg"]) for e in error.value.errors()] == [
        ("current_password", "String should have at most 128 characters")]


def test_new_password_rules_unchanged():
    """The new password still needs 8+ characters and must differ from the current one."""
    with pytest.raises(ValidationError, match="at least 8 characters"):
        PasswordUpdate(current_password="x", new_password="Ab1!", confirm_new_password="Ab1!")
    with pytest.raises(ValidationError, match="must be different"):
        PasswordUpdate(current_password=NEW, new_password=NEW, confirm_new_password=NEW)
