"""
Tests for #43 (rate limiting): app/auth/rate_limit.py, counted in the auth_attempts table.

Following the testing rule, nothing waits for a window to pass: record_attempt() takes
the current time as an argument, so the first tests move the clock themselves. The API
tests turn the limits on with small numbers (the rest of the suite runs with them off)
and give each test client its own made-up address.
"""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.auth.rate_limit import bucket, record_attempt
from app.core.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.auth_attempt import AuthAttempt
from app.models.user import User

PASSWORD = "Passw0rd!"
WINDOW = 300
T0 = datetime(2026, 1, 1, 12, 0, 0)


@pytest.fixture
def db():
    """A session on an empty auth_attempts table (emptied again afterwards)."""
    with SessionLocal() as session:
        session.query(AuthAttempt).delete()
        session.commit()
        yield session
        session.query(AuthAttempt).delete()
        session.commit()


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


# --- the counting itself, with the clock controlled by the test ---------------------

def test_allows_the_limit_then_refuses_with_the_wait(db):
    limits = {"b": 3}
    assert [record_attempt(db, limits, WINDOW, now=at(s)) for s in (0, 10, 20)] == [None] * 3
    # The 4th, 30 s in: allowed again when the first (t=0) leaves the window at t=300
    assert record_attempt(db, limits, WINDOW, now=at(30)) == 270


def test_allowed_again_once_the_oldest_attempt_leaves_the_window(db):
    limits = {"b": 2}
    record_attempt(db, limits, WINDOW, now=at(0))
    record_attempt(db, limits, WINDOW, now=at(100))
    assert record_attempt(db, limits, WINDOW, now=at(299)) == 1
    assert record_attempt(db, limits, WINDOW, now=at(300)) is None  # t=0 has left
    assert record_attempt(db, limits, WINDOW, now=at(301)) == 99    # t=100 is next


def test_refused_attempts_are_not_counted(db):
    """Retrying while blocked doesn't extend the block."""
    limits = {"b": 1}
    record_attempt(db, limits, WINDOW, now=at(0))
    for s in range(10, 200, 10):
        assert record_attempt(db, limits, WINDOW, now=at(s)) == WINDOW - s
    assert db.query(AuthAttempt).count() == 1
    assert record_attempt(db, limits, WINDOW, now=at(WINDOW)) is None


def test_full_bucket_refuses_and_records_in_no_bucket(db):
    limits = {"full": 1, "other": 5}
    record_attempt(db, {"full": 1}, WINDOW, now=at(0))
    assert record_attempt(db, limits, WINDOW, now=at(1)) == WINDOW - 1
    assert db.query(AuthAttempt).filter_by(bucket="other").count() == 0


def test_buckets_are_counted_separately(db):
    record_attempt(db, {"a": 1}, WINDOW, now=at(0))
    assert record_attempt(db, {"b": 1}, WINDOW, now=at(1)) is None
    assert record_attempt(db, {"a": 1}, WINDOW, now=at(2)) is not None


def test_limit_zero_is_off_and_records_nothing(db):
    for s in range(20):
        assert record_attempt(db, {"b": 0}, WINDOW, now=at(s)) is None
    assert db.query(AuthAttempt).count() == 0


def test_old_attempts_are_deleted(db):
    record_attempt(db, {"old": 5}, WINDOW, now=at(0))
    record_attempt(db, {"new": 5}, WINDOW, now=at(WINDOW + 1))
    assert {row.bucket for row in db.query(AuthAttempt)} == {"new"}


def test_buckets_hold_fingerprints_not_the_text():
    key = bucket("login", "user", "Alice@Example.com")
    assert key == bucket("login", "user", "alice@example.com")  # case doesn't matter
    assert "alice" not in key.lower() and len(key.split(":")[2]) == 64


# --- through the API, with small limits ----------------------------------------------

@pytest.fixture
def limits(db, monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_RATE_LIMIT", 3)
    monkeypatch.setattr(settings, "REGISTER_RATE_LIMIT", 2)


def client_from(address: str) -> TestClient:
    return TestClient(app, client=(address, 50000))


def new_account() -> dict:
    name = f"rl{uuid4().hex[:8]}"
    return {"username": name, "email": f"{name}@example.com", "password": PASSWORD,
            "confirm_password": PASSWORD, "first_name": "Rate", "last_name": "Limit"}


def registered(monkeypatch) -> dict:
    """An account registered with the limits briefly off (so it costs no attempts)."""
    account = new_account()
    with monkeypatch.context() as m:
        m.setattr(settings, "REGISTER_RATE_LIMIT", 0)
        assert client_from("10.9.9.9").post("/auth/register", json=account).status_code == 201
    return account


def assert_too_many(response):
    assert response.status_code == 429
    wait = int(response.headers["Retry-After"])
    assert 1 <= wait <= settings.RATE_LIMIT_WINDOW_SECONDS
    assert response.json() == {"detail": f"Too many attempts. Please try again in {wait} seconds."}


@pytest.mark.parametrize("endpoint", ["/auth/login", "/auth/token"])
def test_login_from_one_address_is_limited(limits, monkeypatch, endpoint):
    account = registered(monkeypatch)
    client = client_from("10.0.0.1")

    def login(password):
        body = {"username": account["username"], "password": password}
        return (client.post(endpoint, json=body) if endpoint == "/auth/login"
                else client.post(endpoint, data=body))

    assert [login("Wrong0pass!").status_code for _ in range(3)] == [401] * 3
    assert_too_many(login("Wrong0pass!"))
    assert_too_many(login(PASSWORD))  # the right password waits too


def test_one_username_from_many_addresses_is_limited(limits, monkeypatch):
    account = registered(monkeypatch)
    body = {"username": account["username"], "password": "Wrong0pass!"}
    for n in range(3):
        assert client_from(f"10.0.1.{n}").post("/auth/login", json=body).status_code == 401
    assert_too_many(client_from("10.0.1.99").post("/auth/login", json=body))


def test_one_address_trying_many_usernames_is_limited(limits):
    client = client_from("10.0.2.1")
    for n in range(3):
        assert client.post("/auth/login", json={"username": f"nobody{n}{uuid4().hex[:6]}",
                                                "password": PASSWORD}).status_code == 401
    assert_too_many(client.post("/auth/login", json={"username": "nobodyelse",
                                                     "password": PASSWORD}))


def test_other_addresses_and_users_are_not_affected(limits, monkeypatch):
    blocked, other = registered(monkeypatch), registered(monkeypatch)
    for _ in range(4):
        client_from("10.0.3.1").post("/auth/login", json={"username": blocked["username"],
                                                          "password": "Wrong0pass!"})
    response = client_from("10.0.3.2").post("/auth/login", json={
        "username": other["username"], "password": PASSWORD})
    assert response.status_code == 200


def test_registration_is_limited_and_the_refused_one_is_not_created(limits):
    client = client_from("10.0.4.1")
    assert [client.post("/auth/register", json=new_account()).status_code
            for _ in range(2)] == [201, 201]
    refused = new_account()
    assert_too_many(client.post("/auth/register", json=refused))
    with SessionLocal() as session:
        assert session.query(User).filter_by(username=refused["username"]).count() == 0
    assert client_from("10.0.4.2").post("/auth/register", json=new_account()).status_code == 201


def test_the_table_never_holds_what_was_typed(limits):
    client_from("10.0.5.1").post("/auth/login", json={"username": "typed-a-Passw0rd!",
                                                      "password": PASSWORD})
    with SessionLocal() as session:
        stored = " ".join(row.bucket for row in session.query(AuthAttempt))
    assert stored and "typed" not in stored and "10.0.5.1" not in stored
