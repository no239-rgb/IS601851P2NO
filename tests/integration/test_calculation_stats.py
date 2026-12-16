"""
API tests for the Reports feature: GET /calculations/stats.

Calculations are saved with fixed creation times, so the period tests never depend on
the clock. Each test uses its own users, so other tests' data is never counted.
"""
from datetime import datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.calculation import Calculation
from app.models.user import User

client = TestClient(app)


def make_user(db_session) -> User:
    name = f"st{uuid4().hex[:10]}"
    user = User(username=name, email=f"{name}@example.com", first_name="S", last_name="T",
                password=User.hash_password("Passw0rd!"))
    db_session.add(user)
    db_session.commit()
    return user


def headers(user) -> dict:
    return {"Authorization": f"Bearer {User.create_access_token({'sub': str(user.id)})}"}


def save(db_session, user, calc_type, inputs, when=None):
    calc = Calculation.create(calc_type, user.id, inputs)
    calc.result = calc.get_result()
    if when is not None:
        calc.created_at = calc.updated_at = when
    db_session.add(calc)
    db_session.commit()
    return calc


def stats(user, **params):
    response = client.get("/calculations/stats", headers=headers(user), params=params)
    assert response.status_code == 200, response.text
    return response.json()


def types(report):
    return {entry["type"]: entry for entry in report["by_type"]}


def test_user_without_calculations(db_session):
    report = stats(make_user(db_session))
    assert report["total"] == 0 and report["most_used"] == []
    assert [e["type"] for e in report["by_type"]] == ["addition", "subtraction",
                                                      "multiplication", "division",
                                                      "power", "modulus"]
    assert all(e["count"] == 0 and e["average"] is None for e in report["by_type"])
    assert report["first_at"] is None and report["average"] is None


def test_numbers_for_every_type(db_session):
    user = make_user(db_session)
    save(db_session, user, "addition", [1, 2], datetime(2026, 12, 1, 10))          # 3
    save(db_session, user, "addition", [10, 5], datetime(2026, 12, 2, 10))         # 15
    save(db_session, user, "subtraction", [10, 4, 1], datetime(2026, 12, 3, 10))   # 5
    save(db_session, user, "multiplication", [2, 4], datetime(2026, 12, 4, 10))    # 8
    save(db_session, user, "division", [9, 3], datetime(2026, 12, 5, 10))          # 3

    report = stats(user)
    assert report["total"] == 5
    assert report["average"] == pytest.approx(34 / 5)
    assert (report["minimum"], report["maximum"]) == (3, 15)
    assert report["most_used"] == ["addition"]
    assert (report["first_at"], report["last_at"]) == ("2026-12-01T10:00:00Z",
                                                       "2026-12-05T10:00:00Z")
    addition = types(report)["addition"]
    assert (addition["count"], addition["average"], addition["minimum"],
            addition["maximum"]) == (2, 9, 3, 15)
    assert types(report)["division"]["average"] == 3


def test_only_the_users_own_calculations_are_counted(db_session):
    mine, theirs = make_user(db_session), make_user(db_session)
    save(db_session, mine, "addition", [1, 1])
    for _ in range(3):
        save(db_session, theirs, "division", [100, 2])
    assert stats(mine)["total"] == 1
    assert types(stats(mine))["division"]["count"] == 0
    assert stats(theirs)["total"] == 3


def test_huge_results_do_not_break_the_report(db_session):
    """Two results near the float limit: a float AVG/SUM would overflow (500)."""
    user = make_user(db_session)
    save(db_session, user, "multiplication", [1.7e308, 1])
    save(db_session, user, "multiplication", [1.7e308, 1])
    save(db_session, user, "subtraction", [-1.7e308, 0])
    report = stats(user)
    assert types(report)["multiplication"]["average"] == pytest.approx(1.7e308)
    assert report["average"] == pytest.approx(1.7e308 / 3)
    assert report["minimum"] == pytest.approx(-1.7e308)


def test_period_includes_start_and_excludes_end(db_session):
    user = make_user(db_session)
    save(db_session, user, "addition", [1, 1], datetime(2026, 11, 30, 23, 59, 59))
    save(db_session, user, "addition", [1, 1], datetime(2026, 12, 1, 0, 0, 0))     # at start
    save(db_session, user, "division", [8, 2], datetime(2026, 12, 15, 12, 0, 0))
    save(db_session, user, "division", [8, 2], datetime(2027, 1, 1, 0, 0, 0))      # at end

    report = stats(user, start="2026-12-01T00:00:00Z", end="2027-01-01T00:00:00Z")
    assert report["total"] == 2
    assert (report["start"], report["end"]) == ("2026-12-01T00:00:00Z", "2027-01-01T00:00:00Z")
    assert report["first_at"] == "2026-12-01T00:00:00Z"
    assert stats(user)["total"] == 4                    # without a period: everything


def test_period_in_another_timezone(db_session):
    """Local midnight in New York (UTC-5) is 05:00 UTC."""
    user = make_user(db_session)
    save(db_session, user, "addition", [1, 1], datetime(2026, 12, 1, 4, 59))
    save(db_session, user, "addition", [1, 1], datetime(2026, 12, 1, 5, 0))
    assert stats(user, start="2026-12-01T00:00:00-05:00")["total"] == 1


def test_only_start_or_only_end(db_session):
    user = make_user(db_session)
    save(db_session, user, "addition", [1, 1], datetime(2026, 1, 1))
    save(db_session, user, "addition", [1, 1], datetime(2026, 6, 1))
    assert stats(user, start="2026-03-01T00:00:00Z")["total"] == 1
    assert stats(user, end="2026-03-01T00:00:00Z")["total"] == 1


def test_empty_period(db_session):
    user = make_user(db_session)
    save(db_session, user, "addition", [1, 1], datetime(2026, 12, 1))
    report = stats(user, start="2000-01-01T00:00:00Z", end="2000-12-31T00:00:00Z")
    assert report["total"] == 0 and report["most_used"] == []


@pytest.mark.parametrize("params, message", [
    ({"start": "2026-12-02T00:00:00Z", "end": "2026-12-01T00:00:00Z"}, "must be before its end"),
    ({"start": "2026-12-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"}, "must be before its end"),
    ({"start": "2026-12-01T00:00:00"}, "must include a timezone"),
    ({"start": "not-a-date"}, "datetime"),
    ({"from": "2026-12-01T00:00:00Z"}, "Extra inputs are not permitted"),
], ids=["reversed", "equal", "no-timezone", "not-a-date", "unknown-name"])
def test_bad_periods_are_refused(db_session, params, message):
    response = client.get("/calculations/stats", headers=headers(make_user(db_session)),
                          params=params)
    assert response.status_code == 422
    assert message in response.text


def test_needs_a_logged_in_user():
    assert client.get("/calculations/stats").status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert client.get("/calculations/stats", headers=bad).status_code == 401


def test_stats_is_not_taken_for_a_calculation_id(db_session):
    """The route is declared before /calculations/{calc_id}; other ids still work."""
    user = make_user(db_session)
    calc = save(db_session, user, "addition", [2, 2])
    assert client.get("/calculations/stats", headers=headers(user)).status_code == 200
    one = client.get(f"/calculations/{calc.id}", headers=headers(user))
    assert one.status_code == 200 and one.json()["result"] == 4
