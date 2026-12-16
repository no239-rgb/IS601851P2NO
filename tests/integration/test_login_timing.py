"""
Tests for #43 (timing part): a login with an unknown username must cost the same as one
with a wrong password, so response times don't reveal which accounts exist. Before,
an unknown username skipped bcrypt entirely and answered measurably faster.

Following the testing rule, nothing here measures time: the tests check that both
paths run exactly one bcrypt check, and that the stand-in hash for unknown usernames
has the same bcrypt cost as a real password hash (the cost is what takes the time).
"""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import app.auth.jwt as jwt_module
from app.auth.jwt import DUMMY_PASSWORD_HASH, get_password_hash, verify_password
from app.main import app
from app.models.user import User

PASSWORD = "Passw0rd!"


@pytest.fixture
def bcrypt_checks(monkeypatch):
    """Records the hash each password check is made against."""
    hashes = []
    real_verify = jwt_module.verify_password

    def recording_verify(password, hashed):
        hashes.append(hashed)
        return real_verify(password, hashed)

    monkeypatch.setattr(jwt_module, "verify_password", recording_verify)
    return hashes


def bcrypt_cost(hashed: str) -> str:
    """'$2b$12$...' -> '12' (the number of rounds, as a power of two)."""
    return hashed.split("$")[2]


def registered_user(db_session) -> User:
    name = f"tm{uuid4().hex[:8]}"
    TestClient(app).post("/auth/register", json={
        "username": name, "email": f"{name}@example.com", "password": PASSWORD,
        "confirm_password": PASSWORD, "first_name": "Ti", "last_name": "Ming"})
    return db_session.query(User).filter_by(username=name).one()


def test_unknown_username_still_runs_one_bcrypt_check(db_session, bcrypt_checks):
    assert User.authenticate(db_session, f"nobody{uuid4().hex[:8]}", PASSWORD) is None
    assert bcrypt_checks == [DUMMY_PASSWORD_HASH]


def test_wrong_password_runs_one_bcrypt_check(db_session, bcrypt_checks):
    user = registered_user(db_session)
    assert User.authenticate(db_session, user.username, "Wrong0pass!") is None
    assert bcrypt_checks == [user.password]


def test_dummy_hash_costs_the_same_as_a_real_hash(db_session):
    user = registered_user(db_session)
    assert bcrypt_cost(DUMMY_PASSWORD_HASH) == bcrypt_cost(user.password)
    assert bcrypt_cost(DUMMY_PASSWORD_HASH) == bcrypt_cost(get_password_hash("x"))


@pytest.mark.parametrize("password", ["", PASSWORD, "x" * 72])
def test_dummy_hash_matches_no_password(password):
    assert verify_password(password, DUMMY_PASSWORD_HASH) is False


@pytest.mark.parametrize("endpoint", ["/auth/login", "/auth/token"])
def test_unknown_username_and_wrong_password_get_the_same_answer(db_session, endpoint):
    user = registered_user(db_session)
    client = TestClient(app)

    def login(username, password):
        if endpoint == "/auth/login":
            return client.post(endpoint, json={"username": username, "password": password})
        return client.post(endpoint, data={"username": username, "password": password})

    unknown = login(f"nobody{uuid4().hex[:8]}", PASSWORD)
    wrong = login(user.username, "Wrong0pass!")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json() == {"detail": "Invalid username or password"}
