# app/schemas/stats.py
"""
Schemas for the Reports feature: GET /calculations/stats.

- StatsPeriod: the optional period (start, end) given as query parameters.
- TypeStats: count, average, minimum and maximum result for one operation type.
- CalculationStats: the whole report for the logged-in user.

All times are UTC. The calculations table stores UTC without a timezone, so the
response marks them as UTC ("...Z"), as CalculationResponse does (#24).
"""
from datetime import datetime, timezone
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.calculation import CalculationType


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Mark a naive (UTC) time as UTC; leave an aware one as it is."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class StatsPeriod(BaseModel):
    """
    The period a report covers: calculations created at or after `start` and before
    `end` (end is exclusive, so "1 to 31 December" is start=Dec 1, end=Jan 1). Both are
    optional; without them the report covers all of the user's calculations. Each must
    include a timezone (e.g. "2026-12-01T05:00:00Z"): a bare time would be ambiguous.
    """
    start: Optional[datetime] = Field(
        None, description="Start of the period, inclusive (ISO 8601 with a timezone)",
        examples=["2026-12-01T05:00:00Z"])
    end: Optional[datetime] = Field(
        None, description="End of the period, exclusive (ISO 8601 with a timezone)",
        examples=["2027-01-01T05:00:00Z"])

    model_config = ConfigDict(extra="forbid")

    @field_validator("start", "end")
    @classmethod
    def require_timezone(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None and value.tzinfo is None:
            raise ValueError("must include a timezone, e.g. 2026-12-01T05:00:00Z")
        return value

    @model_validator(mode="after")
    def start_before_end(self) -> "StatsPeriod":
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("The start of the period must be before its end")
        return self

    def naive_utc(self, value: Optional[datetime]) -> Optional[datetime]:
        """The time as naive UTC, the way the calculations table stores it."""
        if value is None:
            return None
        return value.astimezone(timezone.utc).replace(tzinfo=None)


class TypeStats(BaseModel):
    """Numbers for one operation type. Average/minimum/maximum are null when count is 0."""
    type: CalculationType = Field(..., description="Operation type")
    count: int = Field(..., ge=0, description="Number of calculations of this type")
    average: Optional[float] = Field(None, description="Average result")
    minimum: Optional[float] = Field(None, description="Smallest result")
    maximum: Optional[float] = Field(None, description="Largest result")


class CalculationStats(BaseModel):
    """The report for the logged-in user (only their own calculations are counted)."""
    total: int = Field(..., ge=0, description="Number of calculations in the period")
    average: Optional[float] = Field(None, description="Average result over all types")
    minimum: Optional[float] = Field(None, description="Smallest result")
    maximum: Optional[float] = Field(None, description="Largest result")
    first_at: Optional[datetime] = Field(None, description="When the first one was created")
    last_at: Optional[datetime] = Field(None, description="When the latest one was created")
    most_used: List[CalculationType] = Field(
        default_factory=list,
        description="The type(s) used most often (several if tied; empty if none)")
    by_type: List[TypeStats] = Field(
        ..., description="One entry per operation type, in a fixed order, zeros included")
    start: Optional[datetime] = Field(None, description="The period's start, if given")
    end: Optional[datetime] = Field(None, description="The period's end, if given")

    @field_validator("first_at", "last_at", "start", "end", mode="after")
    @classmethod
    def mark_as_utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        """Send times with their timezone ("...Z"), so browsers don't read them as local."""
        return _as_utc(value)

    model_config = ConfigDict(json_schema_extra={"example": {
        "total": 4, "average": 7.25, "minimum": 3.0, "maximum": 15.0,
        "first_at": "2026-12-01T14:00:00Z", "last_at": "2026-12-16T09:30:00Z",
        "most_used": ["addition"],
        "by_type": [
            {"type": "addition", "count": 2, "average": 9.0, "minimum": 3.0, "maximum": 15.0},
            {"type": "subtraction", "count": 0, "average": None, "minimum": None, "maximum": None},
            {"type": "multiplication", "count": 1, "average": 8.0, "minimum": 8.0, "maximum": 8.0},
            {"type": "division", "count": 1, "average": 3.0, "minimum": 3.0, "maximum": 3.0},
        ],
        "start": None, "end": None,
    }})
