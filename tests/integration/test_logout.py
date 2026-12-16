"""
Tests for bug #25: logging out must make the access token stop working on the server.
Before, logout only removed the token from the browser, so a copy kept working until
it expired (30 minutes).
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import jwt

from app.core.config import settings
from app.main import app
from app.models.revoked_token import RevokedToken
from app.models.user import User

PASSWORD = "Passw0rd!"


def register_and_login(client: TestClient) -> tuple[str, dict]:
    name = f"lo{uuid4().hex[:8]}"
    client.post("/auth/register", json={
        "username": name, "email": f"{name}@example.com", "password": PASSWORD,
        "confirm_password": PASSWORD, "first_name": "Log", "last_name": "Out",
    })
    return name, login(client, name)


def login(client: TestClient, name: str) -> dict:
    token = client.post("/auth/login", json={"username": name, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_logout_makes_the_token_stop_working(db_session):
    client = TestClient(app)
    _, headers = register_and_login(client)
    assert client.get("/calculations", headers=headers).status_code == 200

    response = client.post("/auth/logout", headers=headers)
    assert response.status_code == 204

    after = client.get("/calculations", headers=headers)
    assert after.status_code == 401
    assert after.json() == {"detail": "Could not validate credentials"}
    # Logging out twice with the same token is refused too
    assert client.post("/auth/logout", headers=headers).status_code == 401


def test_logout_does_not_affect_other_sessions(db_session):
    client = TestClient(app)
    name, first_session = register_and_login(client)
    second_session = login(client, name)

    assert client.post("/auth/logout", headers=first_session).status_code == 204
    assert client.get("/calculations", headers=second_session).status_code == 200


def test_logout_needs_a_valid_token(db_session):
    client = TestClient(app)
    assert client.post("/auth/logout").status_code == 401
    assert client.post("/auth/logout", headers={"Authorization": "Bearer not.a.token"}).status_code == 401


def test_token_without_id_is_rejected(test_user):
    """Every token the app makes has a jti; one without it could never be logged out."""
    token = jwt.encode(
        {"sub": str(test_user.id), "type": "access",
         "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        settings.JWT_SECRET_KEY, algorithm=settings.ALGORITHM)
    assert User.access_token_claims(token) is None
    response = TestClient(app).get("/calculations", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_logout_removes_expired_entries(db_session):
    old = f"old{uuid4().hex}"
    db_session.add(RevokedToken(jti=old, expires_at=datetime(2000, 1, 1)))
    db_session.commit()

    client = TestClient(app)
    _, headers = register_and_login(client)
    assert client.post("/auth/logout", headers=headers).status_code == 204

    db_session.expire_all()
    assert db_session.get(RevokedToken, old) is None
    assert db_session.query(RevokedToken).count() >= 1  # this logout's own entry


def test_revoke_twice_is_harmless(db_session):
    jti = uuid4().hex
    until = datetime(2999, 1, 1)
    RevokedToken.revoke(db_session, jti, until)
    db_session.commit()
    RevokedToken.revoke(db_session, jti, until)
    db_session.commit()
    assert RevokedToken.is_revoked(db_session, jti)
