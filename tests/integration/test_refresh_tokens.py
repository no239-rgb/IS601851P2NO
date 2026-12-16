"""
Tests for B2, option (a): refresh tokens are gone. Login used to hand out a 7-day
refresh token that no endpoint accepted and that logout could not revoke (#25 revokes
access tokens only). Now login gives one access token, and only access tokens are
accepted anywhere.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from jose import jwt
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.main import app
from app.models.user import User

PASSWORD = "Passw0rd!"


def registered(client: TestClient) -> str:
    name = f"rt{uuid4().hex[:8]}"
    assert client.post("/auth/register", json={
        "username": name, "email": f"{name}@example.com", "password": PASSWORD,
        "confirm_password": PASSWORD, "first_name": "Re", "last_name": "Fresh"}
    ).status_code == 201
    return name


def test_login_reply_has_no_refresh_token(db_session):
    client = TestClient(app)
    name = registered(client)
    body = client.post("/auth/login", json={"username": name, "password": PASSWORD}).json()
    assert "refresh_token" not in body
    assert body["access_token"] and body["token_type"] == "bearer"


def test_form_login_reply_has_only_the_access_token(db_session):
    client = TestClient(app)
    name = registered(client)
    body = client.post("/auth/token", data={"username": name, "password": PASSWORD}).json()
    assert set(body) == {"access_token", "token_type"}


def test_api_docs_list_no_refresh_token():
    schemas = TestClient(app).get("/openapi.json").json()["components"]["schemas"]
    assert "refresh_token" not in schemas["TokenResponse"]["properties"]


def test_user_model_cannot_make_refresh_tokens():
    assert not hasattr(User, "create_refresh_token")


@pytest.mark.parametrize("token_type", ["refresh", None], ids=["refresh", "no-type"])
def test_only_access_tokens_are_accepted(db_session, test_user, token_type):
    """A validly signed token that isn't an access token is refused (401)."""
    claims = {"sub": str(test_user.id), "jti": uuid4().hex,
              "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}
    if token_type:
        claims["type"] = token_type
    token = jwt.encode(claims, settings.JWT_SECRET_KEY, algorithm=settings.ALGORITHM)
    response = TestClient(app).get("/calculations", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_refresh_settings_are_gone_and_an_old_env_line_is_named(tmp_path):
    """An .env that still sets JWT_REFRESH_SECRET_KEY stops the app with that name."""
    assert "JWT_REFRESH_SECRET_KEY" not in Settings.model_fields
    assert "REFRESH_TOKEN_EXPIRE_DAYS" not in Settings.model_fields
    env = tmp_path / ".env"
    env.write_text(f"JWT_SECRET_KEY={'k' * 43}\nJWT_REFRESH_SECRET_KEY={'r' * 43}\n")
    with pytest.raises(ValidationError, match="JWT_REFRESH_SECRET_KEY"):
        Settings(_env_file=env)
