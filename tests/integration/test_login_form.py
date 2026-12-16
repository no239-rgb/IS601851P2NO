"""
API tests for bug #16: logging in through POST /auth/token (the form login Swagger's
"Authorize" button uses) must save the user's last_login, as POST /auth/login does.
authenticate() sets it, but /auth/token never committed, so it was thrown away.

Each check reads the user in a new session, so it sees only what was saved.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.user import User
from app.database import SessionLocal

PASSWORD = "Passw0rd!"


def register(client: TestClient) -> str:
    name = f"form{uuid4().hex[:8]}"
    response = client.post("/auth/register", json={
        "username": name, "email": f"{name}@example.com", "password": PASSWORD,
        "confirm_password": PASSWORD, "first_name": "Form", "last_name": "Login",
    })
    assert response.status_code == 201
    return name


def saved_last_login(username: str):
    with SessionLocal() as session:
        return session.query(User).filter_by(username=username).one().last_login


def form_login(client: TestClient, username: str, password: str = PASSWORD):
    return client.post("/auth/token", data={"username": username, "password": password})


def json_login(client: TestClient, username: str, password: str = PASSWORD):
    return client.post("/auth/login", json={"username": username, "password": password})


@pytest.mark.parametrize("login", [form_login, json_login], ids=["token-form", "login-json"])
def test_successful_login_saves_last_login(db_session, login):
    client = TestClient(app)
    username = register(client)
    assert saved_last_login(username) is None

    before = datetime.now(timezone.utc)
    assert login(client, username).status_code == 200

    last_login = saved_last_login(username)
    assert last_login is not None
    # Set during this request (a minute's leeway on either side for clock rounding)
    assert before - timedelta(minutes=1) <= last_login <= datetime.now(timezone.utc) + timedelta(minutes=1)


@pytest.mark.parametrize("login", [form_login, json_login], ids=["token-form", "login-json"])
def test_failed_login_leaves_last_login_unchanged(db_session, login):
    client = TestClient(app)
    username = register(client)
    assert login(client, username, "Wrong0pass!").status_code == 401
    assert saved_last_login(username) is None


def test_form_login_token_works(db_session):
    """The form login's token is accepted by the API (the commit changes nothing else)."""
    client = TestClient(app)
    username = register(client)
    token = form_login(client, username).json()["access_token"]
    response = client.get("/calculations", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
