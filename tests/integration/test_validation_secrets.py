"""
Tests that 422 replies never send a submitted password back.

FastAPI's 422 errors echo the rejected value ("input"). On main that included passwords:
an over-long password came back in full, and whole-body errors ("Passwords do not
match", a weak password) echoed the entire request body, both passwords included. Each
test checks the reply's whole text for the password, not just one field.
"""
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.main import app, validation_exception_handler
from app.schemas.user import PasswordUpdate

SECRET = "MySecr3t!pw"          # a valid password that must never come back
client = TestClient(app)
PROFILE = {"username": "noecho", "email": "noecho@example.com",
           "first_name": "No", "last_name": "Echo"}


def assert_hidden(response, *secrets):
    assert response.status_code == 422
    for secret in secrets:
        assert secret not in response.text
    assert all("input" not in error for error in response.json()["detail"])


@pytest.mark.parametrize("password", [SECRET + "x" * 70, "Sh0rt!"], ids=["too-long", "too-short"])
def test_register_password_field_error_hides_it(password):
    response = client.post("/auth/register", json={
        **PROFILE, "password": password, "confirm_password": password})
    assert_hidden(response, password)
    assert response.json()["detail"][0]["loc"] == ["body", "password"]


def test_register_mismatch_hides_both_passwords():
    response = client.post("/auth/register", json={
        **PROFILE, "password": SECRET, "confirm_password": SECRET + "X"})
    assert_hidden(response, SECRET)
    assert "Passwords do not match" in response.text


def test_register_weak_password_hides_it():
    response = client.post("/auth/register", json={
        **PROFILE, "password": "weakpassword1", "confirm_password": "weakpassword1"})
    assert_hidden(response, "weakpassword1")


def test_register_other_field_errors_hide_the_password():
    """A bad or missing email echoes the body on main (password included)."""
    bad_email = client.post("/auth/register", json={
        **PROFILE, "email": "nope", "password": SECRET, "confirm_password": SECRET})
    assert_hidden(bad_email, SECRET)
    no_email = {k: v for k, v in PROFILE.items() if k != "email"}
    missing = client.post("/auth/register", json={
        **no_email, "password": SECRET, "confirm_password": SECRET})
    assert_hidden(missing, SECRET)


@pytest.mark.parametrize("body", [[{"password": SECRET}], f"password={SECRET}"],
                         ids=["list", "string"])
def test_register_body_of_the_wrong_shape_is_not_echoed(body):
    assert_hidden(client.post("/auth/register", json=body), SECRET)


def test_login_errors_hide_the_password():
    long_one = SECRET + "x" * 120
    assert_hidden(client.post("/auth/login", json={"username": "a", "password": long_one}),
                  long_one)
    assert_hidden(client.post("/auth/login", json={"username": "", "password": SECRET}),
                  SECRET)
    assert_hidden(client.post("/auth/token", data={"password": SECRET}), SECRET)


def test_password_fields_outside_auth_routes_are_hidden_too():
    """A future route (e.g. password change) is covered by the field names."""
    other = FastAPI()
    other.add_exception_handler(RequestValidationError, validation_exception_handler)

    @other.put("/users/me/password")
    def change(update: PasswordUpdate):  # pragma: no cover (never reached: invalid bodies)
        return {}

    response = TestClient(other).put("/users/me/password", json={
        "current_password": SECRET, "new_password": "Sh0rt!", "confirm_new_password": "Sh0rt!"})
    assert_hidden(response, SECRET, "Sh0rt!")


def test_errors_without_passwords_keep_the_input():
    """Guard: other 422 replies are unchanged (FastAPI's format, input included)."""
    other = FastAPI()
    other.add_exception_handler(RequestValidationError, validation_exception_handler)

    @other.get("/items/{item_id}")
    def item(item_id: int):  # pragma: no cover
        return {}

    error = TestClient(other).get("/items/abc").json()["detail"][0]
    assert error["loc"] == ["path", "item_id"] and error["input"] == "abc"
