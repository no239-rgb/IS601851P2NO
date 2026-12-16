"""
Tests for bug #18: two registrations of the same username or email sent at the same
moment. register() checks for duplicates first, but both requests can pass that check
before either is saved. The database's case-insensitive unique indexes stop the second
one, and the API must answer 400 "Username or email already exists", not 500.
"""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.database import engine
from app.main import app
from app.models.user import User

PASSWORD = "Passw0rd!"
UNIQUE_INDEXES = {"uq_users_username_lower", "uq_users_email_lower"}


def new_user(**overrides) -> dict:
    name = f"Race{uuid4().hex[:8]}"
    data = {
        "username": name, "email": f"{name.lower()}@example.com", "password": PASSWORD,
        "confirm_password": PASSWORD, "first_name": "Race", "last_name": "Test",
    }
    data.update(overrides)
    return data


def user_indexes() -> set:
    return {index["name"] for index in inspect(engine).get_indexes("users")}


def test_users_table_has_case_insensitive_unique_indexes(db_session):
    assert UNIQUE_INDEXES <= user_indexes()


@pytest.mark.parametrize("field", ["username", "email"])
def test_database_rejects_case_duplicate(db_session, field):
    """Even when register()'s check is bypassed, the database refuses the duplicate."""
    first = new_user()
    db_session.add(User(first_name="A", last_name="B", username=first["username"],
                        email=first["email"], password="x"))
    db_session.commit()

    second = new_user()
    second[field] = first[field].upper()
    db_session.add(User(first_name="A", last_name="B", username=second["username"],
                        email=second["email"], password="x"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


@pytest.mark.parametrize("variant", [str, str.upper], ids=["same", "other-case"])
def test_register_race_returns_400_not_500(db_session, monkeypatch, variant):
    """
    Simulates the race: the second request's duplicate check sees nothing (as if the
    first request had not been saved yet), so only the database can stop it.
    """
    client = TestClient(app)
    first = new_user()
    assert client.post("/auth/register", json=first).status_code == 201

    def register_without_check(db, user_data):
        user = User(first_name=user_data["first_name"], last_name=user_data["last_name"],
                    email=user_data["email"], username=user_data["username"],
                    password=User.hash_password(user_data["password"]),
                    is_active=True, is_verified=False)
        db.add(user)
        return user

    monkeypatch.setattr(User, "register", staticmethod(register_without_check))
    second = new_user(username=variant(first["username"]))
    response = client.post("/auth/register", json=second)

    assert response.status_code == 400
    assert response.json() == {"detail": "Username or email already exists"}
    # Only the first account exists, and the API still works after the rollback
    monkeypatch.undo()
    login = client.post("/auth/login", json={"username": first["username"], "password": PASSWORD})
    assert login.status_code == 200
    assert login.json()["email"] == first["email"]
