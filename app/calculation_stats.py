# app/calculation_stats.py
"""
The numbers behind the Reports page (GET /calculations/stats).

One SQL query groups the user's calculations by type and returns, per type: the
number of rows, how many have a result, the sum of the results, the smallest and
largest result, and the first and last creation time. summarize() turns those rows
into the report; it is plain Python, so it is unit-tested without a database.

Averages are computed from sums taken in PostgreSQL's `numeric` type (exact, no
overflow), not with float AVG: results can be as large as ~1.8e308 (#9 only refuses
infinite ones), and adding two of those as floats overflows (PostgreSQL then raises an
error, which would be a 500). An average of finite numbers is always finite again.
"""
import math
from decimal import Decimal
from typing import Iterable, Optional, Sequence
from uuid import UUID

from sqlalchemy import Numeric, cast, func
from sqlalchemy.orm import Session

from app.models.calculation import Calculation
from app.schemas.calculation import CalculationType
from app.schemas.stats import CalculationStats, StatsPeriod, TypeStats

# One row per type: (type, rows, rows_with_result, sum, minimum, maximum, first_at, last_at)
Row = Sequence


def _finite(value) -> Optional[float]:
    """A float, or None for missing or non-finite values (pre-#9 data could hold inf)."""
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _average(total: Optional[Decimal], count: int) -> Optional[float]:
    if not count or total is None:
        return None
    return _finite(Decimal(total) / count)


def summarize(rows: Iterable[Row], period: Optional[StatsPeriod] = None) -> CalculationStats:
    """
    Build the report from the per-type rows. Every CalculationType gets an entry, in the
    enum's order, with zeros for types that have no calculations; rows for unknown types
    (none can be stored, #28) are ignored.
    """
    period = period or StatsPeriod()
    by_name = {str(row[0]): row for row in rows}
    known = [by_name.get(t.value) for t in CalculationType]
    present = [row for row in known if row is not None and row[1]]

    by_type = []
    for calc_type, row in zip(CalculationType, known):
        if row is None or not row[1]:
            by_type.append(TypeStats(type=calc_type, count=0))
            continue
        _, count, with_result, total, minimum, maximum, _, _ = row
        by_type.append(TypeStats(
            type=calc_type, count=count, average=_average(total, with_result),
            minimum=_finite(minimum), maximum=_finite(maximum)))

    total_count = sum(row[1] for row in present)
    sums = [Decimal(row[3]) for row in present if row[3] is not None]
    minimums = [_finite(row[4]) for row in present if _finite(row[4]) is not None]
    maximums = [_finite(row[5]) for row in present if _finite(row[5]) is not None]
    top = max((entry.count for entry in by_type), default=0)

    return CalculationStats(
        total=total_count,
        average=_average(sum(sums, Decimal(0)) if sums else None,
                         sum(row[2] for row in present)),
        minimum=min(minimums, default=None),
        maximum=max(maximums, default=None),
        first_at=min((row[6] for row in present), default=None),
        last_at=max((row[7] for row in present), default=None),
        most_used=[entry.type for entry in by_type if top and entry.count == top],
        by_type=by_type,
        start=period.start,
        end=period.end,
    )


def calculation_stats(db: Session, user_id: UUID,
                      period: Optional[StatsPeriod] = None) -> CalculationStats:
    """The report for one user's calculations, optionally limited to a period."""
    period = period or StatsPeriod()
    query = (
        db.query(
            Calculation.type,
            func.count(),
            func.count(Calculation.result),
            func.sum(cast(Calculation.result, Numeric)),
            func.min(Calculation.result),
            func.max(Calculation.result),
            func.min(Calculation.created_at),
            func.max(Calculation.created_at),
        )
        .filter(Calculation.user_id == user_id)
    )
    start, end = period.naive_utc(period.start), period.naive_utc(period.end)
    if start is not None:
        query = query.filter(Calculation.created_at >= start)
    if end is not None:
        query = query.filter(Calculation.created_at < end)
    return summarize(query.group_by(Calculation.type).all(), period)
