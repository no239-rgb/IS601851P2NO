"""
API tests for POST /auth/login's expires_at (bug #15): it must match the access
token's real lifetime, ACCESS_TOKEN_EXPIRE_MINUTES (30), not a hard-coded 15 minutes.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
import jwt

from app.core.config import settings
from app.main import app
from app.models.user import User

PASSWORD = "Passw0rd!"


def register_and_login(client: TestClient) -> dict:
    name = f"exp{uuid4().hex[:8]}"
    client.post("/auth/register", json={
        "username": name, "email": f"{name}@example.com", "password": PASSWORD,
        "confirm_password": PASSWORD, "first_name": "Exp", "last_name": "Iry",
    })
    response = client.post("/auth/login", json={"username": name, "password": PASSWORD})
    assert response.status_code == 200
    return response.json()


def minutes_from_now(iso_time: str) -> float:
    when = datetime.fromisoformat(iso_time.replace("Z", "+00:00"))
    assert when.tzinfo is not None, "expires_at must carry a time zone"
    return (when - datetime.now(timezone.utc)).total_seconds() / 60


def test_login_expires_at_uses_the_setting(db_session):
    body = register_and_login(TestClient(app))
    assert minutes_from_now(body["expires_at"]) == pytest.approx(
        settings.ACCESS_TOKEN_EXPIRE_MINUTES, abs=1)


def test_login_expires_at_matches_the_token(db_session):
    """The browser's stored expiry and the token's own exp claim agree."""
    body = register_and_login(TestClient(app))
    exp_claim = jwt.decode(body["access_token"], options={"verify_signature": False})["exp"]
    expires_at = datetime.fromisoformat(body["expires_at"].replace("Z", "+00:00"))
    assert abs(expires_at.timestamp() - exp_claim) < 60


@pytest.mark.parametrize("returned", ["naive", "missing"])
def test_login_expires_at_other_inputs(db_session, monkeypatch, returned):
    """
    If authenticate() returns a naive time it is read as UTC; if it returns none,
    the route falls back to the setting (not to 15 minutes).
    """
    real_authenticate = User.authenticate

    def fake_authenticate(db, username, password):
        result = real_authenticate(db, username, password)
        if result is not None:
            if returned == "naive":
                result["expires_at"] = (datetime.now(timezone.utc)
                                        + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
                                        ).replace(tzinfo=None)
            else:
                result.pop("expires_at")
        return result

    monkeypatch.setattr(User, "authenticate", staticmethod(fake_authenticate))
    body = register_and_login(TestClient(app))
    assert minutes_from_now(body["expires_at"]) == pytest.approx(
        settings.ACCESS_TOKEN_EXPIRE_MINUTES, abs=1)
