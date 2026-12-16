"""
API tests for the Phase 8 operation types (power, modulus): Add, Edit, Browse/Read and
Reports, with every refusal checked for its message and for nothing being saved.
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.calculation import Calculation
from app.models.user import User

client = TestClient(app)


def headers(user) -> dict:
    return {"Authorization": f"Bearer {User.create_access_token({'sub': str(user.id)})}"}


def add(user, calc_type, inputs):
    return client.post("/calculations", headers=headers(user),
                       json={"type": calc_type, "inputs": inputs})


def saved_count(db_session, user) -> int:
    db_session.expire_all()
    return db_session.query(Calculation).filter_by(user_id=user.id).count()


@pytest.mark.parametrize("calc_type, inputs, expected", [
    ("power", [2, 10], 1024), ("power", [2, 3, 2], 64), ("power", [4, 0.5], 2),
    ("modulus", [17, 5], 2), ("modulus", [-7, 3], -1), ("modulus", [7.5, 2], 1.5),
])
def test_add_new_types(test_user, calc_type, inputs, expected):
    response = add(test_user, calc_type, inputs)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["type"], body["result"]) == (calc_type, pytest.approx(expected))
    # Browse and Read return them like any other type
    listed = client.get("/calculations", headers=headers(test_user)).json()
    assert body["id"] in [c["id"] for c in listed]
    read = client.get(f"/calculations/{body['id']}", headers=headers(test_user))
    assert read.status_code == 200 and read.json()["type"] == calc_type


@pytest.mark.parametrize("calc_type, inputs, status, message", [
    ("modulus", [10, 0], 422, "Cannot divide by zero"),            # schema, like division
    ("power", [0, -2], 400, "Zero cannot be raised to a negative power."),
    ("power", [-8, 0.5], 400, "A negative number cannot be raised to a fractional power."),
    ("power", [-2, 3, 0.5], 400, "A negative number cannot be raised to a fractional power."),
    ("power", [10, 400], 400, "The result is too large to calculate."),
], ids=["modulus-zero", "zero-negative", "negative-fraction", "running-result", "too-large"])
def test_add_refusals_save_nothing(db_session, test_user, calc_type, inputs, status, message):
    response = add(test_user, calc_type, inputs)
    assert response.status_code == status
    assert message in response.text
    assert saved_count(db_session, test_user) == 0


def test_edit_new_types(test_user):
    calc = add(test_user, "power", [2, 3]).json()
    updated = client.put(f"/calculations/{calc['id']}", headers=headers(test_user),
                         json={"inputs": [3, 4]})
    assert updated.status_code == 200 and updated.json()["result"] == 81


@pytest.mark.parametrize("calc_type, start, bad, message", [
    ("power", [2, 3], [-4, 0.5], "A negative number cannot be raised to a fractional power."),
    ("power", [2, 3], [10, 1000], "The result is too large to calculate."),
    ("modulus", [17, 5], [17, 0], "Cannot divide by zero."),
])
def test_edit_refusals_leave_the_calculation_unchanged(test_user, calc_type, start, bad, message):
    calc = add(test_user, calc_type, start).json()
    response = client.put(f"/calculations/{calc['id']}", headers=headers(test_user),
                          json={"inputs": bad})
    assert response.status_code == 400
    assert message in response.text
    again = client.get(f"/calculations/{calc['id']}", headers=headers(test_user)).json()
    assert (again["inputs"], again["result"]) == (calc["inputs"], calc["result"])


def test_unknown_types_are_still_refused(test_user):
    response = add(test_user, "logarithm", [10, 2])
    assert response.status_code == 422
    assert "power" in response.text and "modulus" in response.text   # listed as allowed


def test_reports_count_the_new_types(test_user):
    for inputs in ([2, 2], [3, 2]):
        add(test_user, "power", inputs)
    add(test_user, "modulus", [17, 5])
    report = client.get("/calculations/stats", headers=headers(test_user)).json()
    by_type = {entry["type"]: entry for entry in report["by_type"]}
    assert report["total"] == 3 and report["most_used"] == ["power"]
    assert (by_type["power"]["count"], by_type["power"]["average"]) == (2, 6.5)
    assert (by_type["modulus"]["count"], by_type["modulus"]["maximum"]) == (1, 2)
