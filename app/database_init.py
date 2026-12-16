"""
Database setup: brings the database's tables up to date with Alembic migrations
(migrations/versions/). Runs at app startup (app/main.py), before the container's
uvicorn starts (Dockerfile CMD: python -m app.database_init), and for the test database
(tests/conftest.py).

- Empty database: every migration runs, which creates all the tables.
- Database already migrated: only the new migrations run (none, usually).
- Database made before migrations were added (by create_all, with no alembic_version
  table): it is adopted without being rebuilt, but only if its tables and indexes match
  the models exactly; it is then marked as up to date. If anything differs, nothing is
  changed and startup stops with the list of differences.

Only one process migrates at a time: the 4 uvicorn workers start together, so each
takes a PostgreSQL advisory lock first, and the others wait and then find nothing to do.
"""
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine

from app.database import Base, engine
import app.models.user  # noqa: F401  (registers users and calculations)
import app.models.revoked_token  # noqa: F401  (registers the revoked_tokens table)
import app.models.auth_attempt  # noqa: F401  (registers the auth_attempts table)

metadata = Base.metadata
ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"
VERSION_TABLE = "alembic_version"
# Any fixed number works; it only has to be the same in every process.
MIGRATION_LOCK_KEY = 601851


def alembic_config(connection: Connection) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["connection"] = connection  # read by migrations/env.py
    return config


def schema_differences(connection: Connection) -> list:
    """What would have to change for the database to match the models ([] = nothing)."""
    context = MigrationContext.configure(connection)
    return [diff for diff in compare_metadata(context, metadata)
            if not (diff[0] == "remove_table" and diff[1].name == VERSION_TABLE)]


def adopt_existing_database(connection: Connection) -> None:
    """Mark a database made before migrations as up to date, if it matches the models."""
    differences = schema_differences(connection)
    if differences:
        listed = "\n".join(f"  - {diff}" for diff in differences)
        raise RuntimeError(
            "The database has tables but no migration history, and they differ from the "
            f"app's models:\n{listed}\nNothing was changed. Back up any data you need, then "
            "reset this database (for the compose database: docker compose down -v, which "
            "deletes its data) and start the app again.")
    command.stamp(alembic_config(connection), "head")
    print("Existing tables match the models; marked as up to date (nothing rebuilt).")


def init_db(bind: Engine = engine) -> None:
    """Bring the database up to date (see the module docstring)."""
    print("Running database migrations...")
    with bind.begin() as connection:
        # Held until this transaction ends, so other processes wait here
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"),
                           {"key": MIGRATION_LOCK_KEY})
        tables = set(inspect(connection).get_table_names())
        if VERSION_TABLE not in tables and tables & set(metadata.tables):
            adopt_existing_database(connection)
        command.upgrade(alembic_config(connection), "head")
    print("Database is up to date.")


def drop_db(bind: Engine = engine) -> None:
    """Remove every table, including the migration history (used by the tests)."""
    metadata.drop_all(bind=bind)
    with bind.begin() as connection:
        connection.execute(text(f"DROP TABLE IF EXISTS {VERSION_TABLE}"))


if __name__ == "__main__":
    init_db() # pragma: no cover
