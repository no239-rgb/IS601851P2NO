"""
Tests for B5: a new calculation's created_at and updated_at are one and the same time.
They used to come from two separate default calls and differed by microseconds, so the
View page needed a 1-second threshold to decide whether a calculation had been edited
(and missed edits made within that second). Now they are equal until the first edit,
and the page compares them exactly.
"""
from datetime import datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.calculation import Calculation

PASSWORD = "Passw0rd!"


def logged_in_client() -> TestClient:
    client = TestClient(app)
    name = f"ts{uuid4().hex[:8]}"
    client.post("/auth/register", json={
        "username": name, "email": f"{name}@example.com", "password": PASSWORD,
        "confirm_password": PASSWORD, "first_name": "Time", "last_name": "Stamp"})
    token = client.post("/auth/login", json={"username": name, "password": PASSWORD}
                        ).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def saved(calc_id: str) -> Calculation:
    with SessionLocal() as session:
        return session.get(Calculation, calc_id)


def test_new_calculation_has_equal_timestamps(db_session):
    client = logged_in_client()
    body = client.post("/calculations", json={"type": "addition", "inputs": [1, 2]}).json()
    assert body["created_at"] == body["updated_at"]
    row = saved(body["id"])
    assert row.created_at == row.updated_at


def test_model_create_has_equal_timestamps(db_session, test_user):
    """The same holds for calculations saved through the model directly."""
    for kind in ("addition", "subtraction", "multiplication", "division"):
        calc = Calculation.create(kind, test_user.id, [6, 3])
        db_session.add(calc)
        db_session.commit()
        assert calc.created_at == calc.updated_at


def test_given_timestamps_are_kept(db_session, test_user):
    """Explicit values (e.g. imported data) are not overwritten."""
    created, updated = datetime(2020, 1, 2, 3, 4, 5), datetime(2021, 6, 7, 8, 9, 10)
    calc = Calculation.create("addition", test_user.id, [1, 1])
    calc.created_at, calc.updated_at = created, updated
    db_session.add(calc)
    db_session.commit()
    assert (saved(calc.id).created_at, saved(calc.id).updated_at) == (created, updated)


def test_edit_makes_updated_at_later(db_session):
    client = logged_in_client()
    body = client.post("/calculations", json={"type": "addition", "inputs": [1, 2]}).json()
    edited = client.put(f"/calculations/{body['id']}", json={"inputs": [3, 4]}).json()
    assert edited["created_at"] == body["created_at"]
    assert edited["updated_at"] > edited["created_at"]
