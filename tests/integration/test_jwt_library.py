"""
Tests for the JWT library switch (python-jose -> PyJWT).

python-jose 3.5.0 has an unfixed CRITICAL finding (CVE-2026-85394, algorithm confusion)
and pulls in ecdsa, which has an unfixed HIGH one (CVE-2024-23342). The app was not
exploitable (one HS256 secret, algorithms always restricted), but the packages were in
the image. The first test checks requirements.txt, which CI and the image install; the
rest check token handling with tokens built by hand (hmac + base64), so they don't
depend on either library: the format is unchanged, so sessions survive the upgrade, and
every kind of bad token is still refused.
"""
import base64
import hashlib
import hmac
import json
import time
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.models.user import User

REQUIREMENTS = Path(__file__).resolve().parents[2] / "requirements.txt"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_token(claims, key=None, alg="HS256"):
    """A JWT written by hand: header.payload.signature, as both libraries write it."""
    key = settings.JWT_SECRET_KEY if key is None else key
    header = b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    payload = b64(json.dumps(claims).encode())
    signing_input = f"{header}.{payload}".encode()
    if alg == "none":
        return f"{header}.{payload}."
    digest = {"HS256": hashlib.sha256, "HS512": hashlib.sha512}[alg]
    signature = hmac.new(key.encode(), signing_input, digest).digest()
    return f"{header}.{payload}.{b64(signature)}"


def claims_for(user, **changes):
    claims = {"sub": str(user.id), "type": "access", "jti": uuid4().hex,
              "iat": int(time.time()), "exp": int(time.time()) + 300}
    claims.update(changes)
    return claims


def status_with(token):
    return TestClient(app).get(
        "/calculations", headers={"Authorization": f"Bearer {token}"}).status_code


def test_requirements_use_pyjwt_not_python_jose():
    names = {line.split("==")[0].strip().lower()
             for line in REQUIREMENTS.read_text().splitlines()
             if line.strip() and not line.startswith("#")}
    assert "pyjwt" in names
    assert not names & {"python-jose", "ecdsa", "rsa", "pyasn1"}


def test_login_token_is_a_standard_hs256_jwt(db_session, test_user):
    token = User.create_access_token({"sub": str(test_user.id)})
    header = json.loads(base64.urlsafe_b64decode(token.split(".")[0] + "=="))
    assert header == {"alg": "HS256", "typ": "JWT"}
    claims = User.access_token_claims(token)
    assert claims and claims["user_id"] == test_user.id


def test_hand_made_token_in_the_old_format_is_accepted(db_session, test_user):
    """Tokens issued before the switch (same format) keep working."""
    assert status_with(make_token(claims_for(test_user))) == 200


@pytest.mark.parametrize("bad", ["alg-none", "hs512", "other-secret", "expired",
                                 "tampered", "sub-not-a-string"])
def test_bad_tokens_are_refused(db_session, test_user, bad):
    if bad == "alg-none":
        token = make_token(claims_for(test_user), alg="none")
    elif bad == "hs512":
        token = make_token(claims_for(test_user), alg="HS512")
    elif bad == "other-secret":
        token = make_token(claims_for(test_user), key="x" * 43)
    elif bad == "expired":
        token = make_token(claims_for(test_user, exp=int(time.time()) - 60))
    elif bad == "tampered":
        header, _, signature = make_token(claims_for(test_user)).split(".")
        other = b64(json.dumps(claims_for(test_user, sub=str(uuid4()))).encode())
        token = f"{header}.{other}.{signature}"
    else:
        token = make_token(claims_for(test_user, sub=12345))
    assert User.access_token_claims(token) is None
    assert status_with(token) == 401
