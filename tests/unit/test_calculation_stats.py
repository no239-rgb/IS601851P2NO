"""
Unit tests for the Reports numbers (app/calculation_stats.py summarize) and the period
rules (app/schemas/stats.py StatsPeriod). No database: summarize() gets the rows the
SQL query would return, one per type:
(type, rows, rows_with_result, sum, minimum, maximum, first_at, last_at).
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.calculation_stats import summarize
from app.schemas.stats import StatsPeriod

T1 = datetime(2026, 12, 1, 9, 0)
T2 = datetime(2026, 12, 5, 9, 0)
T3 = datetime(2026, 12, 9, 9, 0)
TYPES = ["addition", "subtraction", "multiplication", "division", "power", "modulus"]


def row(calc_type, count, total, minimum, maximum, first=T1, last=T2, with_result=None):
    return (calc_type, count, count if with_result is None else with_result,
            None if total is None else Decimal(str(total)), minimum, maximum, first, last)


def by_type(stats):
    return {entry.type.value: entry for entry in stats.by_type}


def test_no_calculations_lists_every_type_with_zero():
    stats = summarize([])
    assert stats.total == 0
    assert [entry.type.value for entry in stats.by_type] == TYPES
    assert all(e.count == 0 and e.average is None and e.minimum is None and e.maximum is None
               for e in stats.by_type)
    assert (stats.average, stats.minimum, stats.maximum) == (None, None, None)
    assert (stats.first_at, stats.last_at, stats.most_used) == (None, None, [])


def test_one_type():
    stats = summarize([row("addition", 2, 18, 3.0, 15.0)])
    addition = by_type(stats)["addition"]
    assert (addition.count, addition.average, addition.minimum, addition.maximum) == (2, 9.0, 3.0, 15.0)
    assert by_type(stats)["division"].count == 0
    assert stats.total == 2 and [t.value for t in stats.most_used] == ["addition"]


def test_overall_average_is_over_all_results_not_an_average_of_averages():
    stats = summarize([row("addition", 2, 18, 3.0, 15.0), row("division", 1, 3, 3.0, 3.0),
                       row("multiplication", 1, 8, 8.0, 8.0)])
    assert stats.total == 4
    assert stats.average == 29 / 4        # the average of the 3 averages would be 6.67
    assert (stats.minimum, stats.maximum) == (3.0, 15.0)


def test_ties_list_every_most_used_type_in_a_fixed_order():
    stats = summarize([row("division", 2, 4, 2.0, 2.0), row("addition", 2, 6, 3.0, 3.0)])
    assert [t.value for t in stats.most_used] == ["addition", "division"]


def test_first_and_last_cover_all_types():
    stats = summarize([row("addition", 1, 1, 1.0, 1.0, first=T2, last=T2),
                       row("division", 1, 1, 1.0, 1.0, first=T1, last=T3)])
    assert (stats.first_at, stats.last_at) == (T1.replace(tzinfo=timezone.utc),
                                               T3.replace(tzinfo=timezone.utc))
    assert stats.model_dump(mode="json")["last_at"] == "2026-12-09T09:00:00Z"


def test_huge_results_average_without_overflow():
    """Two results near the float limit: their float sum would be inf (#9 allows them)."""
    big = 1.7e308
    stats = summarize([row("addition", 2, Decimal(big) * 2, big, big)])
    assert by_type(stats)["addition"].average == big
    assert stats.average == big


def test_rows_without_a_result_are_counted_but_not_averaged():
    stats = summarize([row("addition", 3, 10, 4.0, 6.0, with_result=2)])
    assert by_type(stats)["addition"].count == 3
    assert by_type(stats)["addition"].average == 5.0


def test_non_finite_values_become_null():
    """Data saved before #9 could hold inf: shown as null, never an error."""
    stats = summarize([row("addition", 1, None, float("inf"), float("inf"), with_result=0)])
    addition = by_type(stats)["addition"]
    assert (addition.average, addition.minimum, addition.maximum) == (None, None, None)


def test_unknown_types_are_ignored():
    stats = summarize([row("calculation", 5, 5, 1.0, 1.0), row("addition", 1, 2, 2.0, 2.0)])
    assert stats.total == 1


# ---- StatsPeriod ----------------------------------------------------------------------

def test_period_is_optional():
    period = StatsPeriod()
    assert (period.start, period.end) == (None, None)


def test_period_needs_a_timezone():
    with pytest.raises(ValidationError, match="must include a timezone"):
        StatsPeriod(start="2026-12-01T00:00:00")


@pytest.mark.parametrize("gap", [timedelta(0), timedelta(hours=-1)], ids=["equal", "reversed"])
def test_period_start_must_be_before_end(gap):
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with pytest.raises(ValidationError, match="must be before its end"):
        StatsPeriod(start=start, end=start + gap)


def test_period_converts_to_naive_utc():
    period = StatsPeriod(start="2026-12-01T00:00:00-05:00")
    assert period.naive_utc(period.start) == datetime(2026, 12, 1, 5, 0)


def test_period_refuses_unknown_names():
    with pytest.raises(ValidationError):
        StatsPeriod(start="2026-12-01T00:00:00Z", **{"from": "2026-12-01T00:00:00Z"})
