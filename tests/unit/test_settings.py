"""
Tests for the settings' .env handling (app/core/config.py).

The settings refuse any .env line they don't know, so a mistyped name stops the app with
an error naming it instead of being ignored. TEST_DATABASE_URL, which the README says
may go in .env (tests/conftest.py reads it), used to be one of those unknown lines, so
putting it there stopped the app and the test suite. It is now a known, optional setting.
"""
import pytest
from pydantic import ValidationError

from app.core.config import Settings

SECRET = "k" * 43
TEST_URL = "postgresql://postgres:postgres@localhost:5432/other_test_db"


@pytest.fixture(autouse=True)
def no_settings_in_environment(monkeypatch):
    """Environment variables win over .env, and compose and CI set TEST_DATABASE_URL
    (and the suite sets DATABASE_URL), so these tests read the .env file alone."""
    for name in ("TEST_DATABASE_URL", "DATABASE_URL", "JWT_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)


def settings_from(tmp_path, *lines):
    env = tmp_path / ".env"
    env.write_text("\n".join((f"JWT_SECRET_KEY={SECRET}",) + lines) + "\n")
    return Settings(_env_file=env)


def test_test_database_url_may_be_in_env_file(tmp_path):
    assert settings_from(tmp_path, f"TEST_DATABASE_URL={TEST_URL}").TEST_DATABASE_URL == TEST_URL


def test_test_database_url_is_optional(tmp_path):
    assert settings_from(tmp_path).TEST_DATABASE_URL is None


def test_test_database_url_does_not_change_the_app_database(tmp_path):
    loaded = settings_from(tmp_path, f"TEST_DATABASE_URL={TEST_URL}")
    assert loaded.DATABASE_URL != TEST_URL


def test_unknown_env_lines_are_still_refused(tmp_path):
    """Typo protection stays: a misspelled setting is named, not silently ignored."""
    with pytest.raises(ValidationError, match="JWT_SECRET_KY"):
        settings_from(tmp_path, "JWT_SECRET_KY=typo")
