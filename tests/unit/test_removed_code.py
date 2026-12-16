"""
Guards for #27: unused duplicate code that was removed must not come back.

- app/auth/jwt.py had its own get_current_user (and decode_token, oauth2_scheme). The
  routes use app/auth/dependencies.py, which also refuses logged-out tokens (#25); the
  jwt.py copy did not, so a route that imported it by mistake would accept them.
- app/schemas/base.py was an unused copy of the user schemas with different, weaker
  rules than app/schemas/user.py.
"""
import importlib

import pytest

import app.auth.jwt


@pytest.mark.parametrize("name", ["get_current_user", "decode_token", "oauth2_scheme"])
def test_jwt_module_has_no_second_login_check(name):
    assert not hasattr(app.auth.jwt, name)


def test_jwt_module_keeps_what_the_app_uses():
    for name in ("verify_password", "get_password_hash", "create_token"):
        assert callable(getattr(app.auth.jwt, name))


def test_unused_schema_copy_is_gone():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("app.schemas.base")
