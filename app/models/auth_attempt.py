"""
AuthAttempt: one row per login or registration attempt that the rate limiter let
through (#43; app/auth/rate_limit.py). Counting in the database, not in memory, makes
the limit hold across all uvicorn workers (the image runs 4) and across restarts.

bucket says what is counted, e.g. "login:ip:<sha256>" or "login:user:<sha256>". The
client address and username are stored only as SHA-256 fingerprints, so the table
never holds the text people typed (a username field sometimes gets a password).
Rows older than the window are deleted on every check.
"""
from sqlalchemy import Column, DateTime, Index, Integer, String

from app.database import Base


class AuthAttempt(Base):
    __tablename__ = "auth_attempts"

    id = Column(Integer, primary_key=True)
    bucket = Column(String(100), nullable=False)
    attempted_at = Column(DateTime, nullable=False)  # naive UTC, like the other tables

    __table_args__ = (
        # Counting one bucket's recent attempts, and purging old rows
        Index("ix_auth_attempts_bucket_attempted_at", "bucket", "attempted_at"),
        Index("ix_auth_attempts_attempted_at", "attempted_at"),
    )
