"""
Tests for bug #49: a password of the wrong length sent straight to the API (Swagger, curl)
got the same 422 message twice, once for password and once for confirm_password, and
the page helper joined them ("...at most 72 characters. String should have at most 72
characters"). The confirmation only has to match the password, so it no longer has its
own length limits; the password's limits and every other rule are unchanged.
"""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.schemas.user import PasswordUpdate

GOOD = "Passw0rd!"


def registration(password: str, confirm: str = None) -> dict:
    name = f"cp{uuid4().hex[:8]}"
    return {"username": name, "email": f"{name}@example.com", "password": password,
            "confirm_password": password if confirm is None else confirm,
            "first_name": "Conf", "last_name": "Irm"}


@pytest.mark.parametrize("password, message", [
    ("Aa1!" + "x" * 69, "String should have at most 72 characters"),   # 73
    ("Aa1!" + "x" * 124, "String should have at most 72 characters"),  # 128
    ("Aa1!x", "String should have at least 8 characters"),             # 5
], ids=["73", "128", "5"])
def test_wrong_length_password_gets_one_message(db_session, password, message):
    response = TestClient(app).post("/auth/register", json=registration(password))
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert [(error["loc"][-1], error["msg"]) for error in errors] == [("password", message)]


def test_mismatched_confirmation_is_still_refused(db_session):
    response = TestClient(app).post("/auth/register",
                                    json=registration(GOOD, confirm=GOOD + "x"))
    assert response.status_code == 422
    assert [error["msg"] for error in response.json()["detail"]] == [
        "Value error, Passwords do not match"]


def test_confirmation_is_still_required(db_session):
    data = registration(GOOD)
    del data["confirm_password"]
    response = TestClient(app).post("/auth/register", json=data)
    assert response.status_code == 422
    assert [error["loc"][-1] for error in response.json()["detail"]] == ["confirm_password"]


def test_valid_registration_still_works(db_session):
    assert TestClient(app).post("/auth/register", json=registration(GOOD)).status_code == 201


def test_password_update_wrong_length_gets_one_message():
    """The (not yet routed) password change schema has the same rule."""
    too_long = "Aa1!" + "x" * 69
    with pytest.raises(ValidationError) as error:
        PasswordUpdate(current_password=GOOD, new_password=too_long,
                       confirm_new_password=too_long)
    assert [(e["loc"][-1], e["msg"]) for e in error.value.errors()] == [
        ("new_password", "String should have at most 72 characters")]
