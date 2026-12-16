"""
Rate limiting for login and registration (#43): after too many attempts in a window,
the client gets 429 "Too many attempts" with a Retry-After header, until enough of its
earlier attempts are older than the window (a sliding window).

- Login (/auth/login, /auth/token): LOGIN_RATE_LIMIT attempts per client address, and
  the same number per username, so guessing one account's password is slow even from
  many addresses. Registration: REGISTER_RATE_LIMIT per client address.
- RATE_LIMIT_WINDOW_SECONDS is the window. A limit of 0 turns that limit off (the test
  suite does this; tests/integration/test_rate_limit.py turns them on).
- Attempts are counted in the database (app/models/auth_attempt.py), so all uvicorn
  workers share the count. Each bucket is locked while it is counted, so simultaneous
  requests cannot all slip in under the limit. Refused attempts are not counted, so
  retrying while blocked does not extend the block.
- The client address is what the server sees (request.client.host). Behind a proxy or
  Docker's port mapping that can be the proxy's address for every client; then
  uvicorn's --proxy-headers with --forwarded-allow-ips is needed for per-client limits.
"""
import hashlib
import math
from datetime import datetime, timedelta
from typing import Dict, Optional

from fastapi import HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.auth_attempt import AuthAttempt
from app.models.calculation import utcnow_naive


def bucket(action: str, kind: str, value: str) -> str:
    """'login', 'user', 'Alice' -> 'login:user:<sha256 of alice>' (never the text itself)."""
    return f"{action}:{kind}:{hashlib.sha256(value.lower().encode('utf-8')).hexdigest()}"


def record_attempt(db: Session, limits: Dict[str, int], window_seconds: int,
                   now: Optional[datetime] = None) -> Optional[int]:
    """
    Count one attempt in every bucket of `limits` ({bucket: max attempts in the window}),
    unless one of them is already full. Returns None if the attempt is allowed (and
    recorded), or the number of seconds to wait if it is refused (nothing recorded).
    Commits, which also releases the bucket locks.
    """
    now = now or utcnow_naive()
    window = timedelta(seconds=window_seconds)
    keys = sorted(key for key, limit in limits.items() if limit > 0)  # sorted: no deadlocks
    if not keys:
        return None

    for key in keys:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": key})
    db.query(AuthAttempt).filter(AuthAttempt.attempted_at <= now - window).delete(
        synchronize_session=False)

    wait = 0
    for key in keys:
        times = [row.attempted_at for row in db.query(AuthAttempt.attempted_at)
                 .filter(AuthAttempt.bucket == key, AuthAttempt.attempted_at > now - window)
                 .order_by(AuthAttempt.attempted_at)]
        if len(times) >= limits[key]:
            # Allowed again once enough of these attempts have left the window
            frees_up_at = times[len(times) - limits[key]] + window
            wait = max(wait, math.ceil((frees_up_at - now).total_seconds()), 1)

    if not wait:
        db.add_all(AuthAttempt(bucket=key, attempted_at=now) for key in keys)
    db.commit()
    return wait or None


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def enforce(db: Session, request: Request, action: str, username: Optional[str] = None) -> None:
    """Raise 429 if this login ("login") or registration ("register") is over a limit."""
    address = client_address(request)
    if action == "login":
        limits = {bucket("login", "ip", address): settings.LOGIN_RATE_LIMIT}
        if username:
            limits[bucket("login", "user", username)] = settings.LOGIN_RATE_LIMIT
    else:
        limits = {bucket(action, "ip", address): settings.REGISTER_RATE_LIMIT}

    wait = record_attempt(db, limits, settings.RATE_LIMIT_WINDOW_SECONDS)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Please try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )
