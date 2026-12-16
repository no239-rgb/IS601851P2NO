"""
Tests for the user schemas the app actually uses (app/schemas/user.py).

These replace tests/integration/test_schema_base.py, which tested app/schemas/base.py:
an unused copy with different rules (no special character needed, login fields with
registration's minimum lengths). The useful cases are kept here, against the real
rules; the password length limits have their own tests (test_password_length.py,
test_confirm_password.py).
"""
import pytest
from pydantic import ValidationError

from app.schemas.user import UserBase, UserCreate, UserLogin

PASSWORD = "SecurePass123!"
PERSON = {"first_name": "John", "last_name": "Doe", "email": "john.doe@example.com",
          "username": "johndoe"}


def create(password: str = PASSWORD, **changes) -> UserCreate:
    return UserCreate(**{**PERSON, **changes}, password=password, confirm_password=password)


def test_user_base_valid():
    user = UserBase(**PERSON)
    assert (user.first_name, user.email, user.username) == ("John", "john.doe@example.com", "johndoe")


@pytest.mark.parametrize("field, value", [
    ("email", "invalid-email"),
    ("username", "jd"),            # under 3 characters
    ("username", "j" * 51),        # over 50
    ("first_name", ""),
    ("last_name", "x" * 51),
], ids=["bad-email", "short-username", "long-username", "empty-first-name", "long-last-name"])
def test_user_base_refuses_bad_fields(field, value):
    with pytest.raises(ValidationError) as error:
        UserBase(**{**PERSON, field: value})
    assert [e["loc"][-1] for e in error.value.errors()] == [field]


def test_user_create_valid():
    user = create()
    assert user.username == "johndoe" and user.password == PASSWORD


@pytest.mark.parametrize("password, message", [
    ("lowercase1!", "at least one uppercase letter"),
    ("UPPERCASE1!", "at least one lowercase letter"),
    ("NoDigitsHere!", "at least one digit"),
    ("SecurePass123", "at least one special character"),
], ids=["no-upper", "no-lower", "no-digit", "no-special"])
def test_user_create_password_rules(password, message):
    with pytest.raises(ValidationError, match=message):
        create(password)


def test_user_login_only_needs_both_fields_filled_in():
    """Any length is checked against the account (401 if wrong), not refused here (#17)."""
    assert UserLogin(username="jd", password="short").username == "jd"
    with pytest.raises(ValidationError) as error:
        UserLogin(username="", password="")
    assert [e["loc"][-1] for e in error.value.errors()] == ["username", "password"]
