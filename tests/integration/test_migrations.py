"""
Tests for the Alembic migrations (app/database_init.py, migrations/).

Each test gets its own empty PostgreSQL schema inside the test database, with a
connection whose search_path points at it, so migrations, create_all and deliberate
damage (a dropped index) stay inside that schema and never touch the tables the other
tests use. The schema is dropped afterwards.
"""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

import app.main
from app.database import engine
from app.database_init import (ALEMBIC_INI, VERSION_TABLE, drop_db, init_db, metadata,
                               schema_differences)

HEAD = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
APP_TABLES = {"users", "calculations", "revoked_tokens", "auth_attempts"}
BASELINE = "c17cf018d747"


@pytest.fixture
def scratch():
    """An engine whose tables all go into a new, empty schema."""
    name = f"migration_test_{uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {name}"))
    scratch_engine = create_engine(engine.url,
                                   connect_args={"options": f"-csearch_path={name}"})
    scratch_engine.schema_name = name
    try:
        yield scratch_engine
    finally:
        scratch_engine.dispose()
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {name} CASCADE"))


def tables(bind) -> set:
    return set(inspect(bind).get_table_names())


def version(bind):
    with bind.connect() as conn:
        return conn.execute(text(f"SELECT version_num FROM {VERSION_TABLE}")).scalars().all()


def schema_snapshot(schema: str) -> dict:
    """Every column, constraint and index of the app's tables in one schema, as text."""
    with engine.connect() as conn:
        columns = conn.execute(text(
            "SELECT table_name, column_name, data_type, character_maximum_length,"
            " is_nullable, column_default FROM information_schema.columns"
            " WHERE table_schema = :s AND table_name <> :v ORDER BY 1, 2"),
            {"s": schema, "v": VERSION_TABLE}).all()
        constraints = conn.execute(text(
            "SELECT c.relname, con.conname, con.contype, pg_get_constraintdef(con.oid)"
            " FROM pg_constraint con JOIN pg_class c ON c.oid = con.conrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = :s AND c.relname <> :v ORDER BY 1, 2"),
            {"s": schema, "v": VERSION_TABLE}).all()
        indexes = conn.execute(text(
            "SELECT tablename, indexname, indexdef FROM pg_indexes"
            " WHERE schemaname = :s AND tablename <> :v ORDER BY 1, 2"),
            {"s": schema, "v": VERSION_TABLE}).all()
    as_text = lambda rows: [tuple(str(v).replace(f"{schema}.", "") for v in row) for row in rows]
    return {"columns": as_text(columns), "constraints": as_text(constraints),
            "indexes": as_text(indexes)}


def test_migrations_build_exactly_the_tables_create_all_builds(scratch):
    """The baseline migration matches the models: same columns, constraints, indexes."""
    init_db(bind=scratch)
    migrated = schema_snapshot(scratch.schema_name)

    other = create_engine(engine.url, connect_args={
        "options": f"-csearch_path={scratch.schema_name}_ca"})
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {scratch.schema_name}_ca"))
    try:
        metadata.create_all(bind=other)
        made_by_create_all = schema_snapshot(f"{scratch.schema_name}_ca")
    finally:
        other.dispose()
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {scratch.schema_name}_ca CASCADE"))

    assert migrated == made_by_create_all
    index_definitions = {name: definition for _, name, definition in migrated["indexes"]}
    # 4 primary keys, 5 on users, 2 on calculations, 2 on auth_attempts
    assert len(index_definitions) == 13
    assert "(lower((username)::text))" in index_definitions["uq_users_username_lower"]
    assert "(lower((email)::text))" in index_definitions["uq_users_email_lower"]
    with scratch.connect() as conn:
        assert schema_differences(conn) == []


def test_empty_database_is_migrated_to_the_latest_version(scratch):
    assert tables(scratch) == set()
    init_db(bind=scratch)
    assert tables(scratch) == APP_TABLES | {VERSION_TABLE}
    assert version(scratch) == [HEAD]


def test_running_again_changes_nothing(scratch):
    init_db(bind=scratch)
    before = schema_snapshot(scratch.schema_name)
    init_db(bind=scratch)
    assert schema_snapshot(scratch.schema_name) == before
    assert version(scratch) == [HEAD]


def test_database_made_before_migrations_is_adopted_not_rebuilt(scratch, capsys):
    """Tables from create_all with no history: marked up to date, and the data stays."""
    metadata.create_all(bind=scratch)
    with scratch.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, username, email, password, first_name, last_name,"
            " created_at, updated_at) VALUES (gen_random_uuid(), 'kept', 'kept@example.com',"
            " 'x', 'K', 'E', now(), now())"))

    init_db(bind=scratch)

    assert version(scratch) == [HEAD]
    with scratch.connect() as conn:
        assert conn.execute(text("SELECT username FROM users")).scalars().all() == ["kept"]
    assert "marked as up to date (nothing rebuilt)" in capsys.readouterr().out


@pytest.mark.parametrize("damage, named", [
    ("DROP INDEX uq_users_username_lower", "uq_users_username_lower"),
    ("DROP TABLE revoked_tokens", "revoked_tokens"),
], ids=["missing-index", "missing-table"])
def test_database_made_before_migrations_that_differs_is_refused(scratch, damage, named):
    """It is not marked up to date or changed; the error names what differs."""
    metadata.create_all(bind=scratch)
    with scratch.begin() as conn:
        conn.execute(text(damage))
    before = schema_snapshot(scratch.schema_name)

    with pytest.raises(RuntimeError, match="differ from the app's models") as error:
        init_db(bind=scratch)

    assert named in str(error.value)
    assert VERSION_TABLE not in tables(scratch)
    assert schema_snapshot(scratch.schema_name) == before


def test_database_at_the_baseline_is_upgraded_and_keeps_its_data(scratch):
    """A database migrated before auth_attempts existed gets it on the next start."""
    with scratch.begin() as conn:
        config = Config(str(ALEMBIC_INI))
        config.attributes["connection"] = conn
        command.upgrade(config, BASELINE)
        conn.execute(text(
            "INSERT INTO users (id, username, email, password, first_name, last_name,"
            " created_at, updated_at) VALUES (gen_random_uuid(), 'kept', 'kept@example.com',"
            " 'x', 'K', 'E', now(), now())"))
    assert "auth_attempts" not in tables(scratch)

    init_db(bind=scratch)

    assert version(scratch) == [HEAD] != [BASELINE]
    assert tables(scratch) == APP_TABLES | {VERSION_TABLE}
    with scratch.connect() as conn:
        assert conn.execute(text("SELECT username FROM users")).scalars().all() == ["kept"]
        assert schema_differences(conn) == []


def test_simultaneous_startups_migrate_once(scratch):
    """The 4 uvicorn workers start together: all must succeed, with one history row."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        for future in [pool.submit(init_db, scratch) for _ in range(6)]:
            future.result()
    assert tables(scratch) == APP_TABLES | {VERSION_TABLE}
    assert version(scratch) == [HEAD]


def test_downgrade_to_base_removes_every_table(scratch):
    init_db(bind=scratch)
    with scratch.begin() as conn:
        config = Config(str(ALEMBIC_INI))
        config.attributes["connection"] = conn
        command.downgrade(config, "base")
    assert tables(scratch) == {VERSION_TABLE}
    assert version(scratch) == []


def test_drop_db_removes_the_tables_and_the_history(scratch):
    init_db(bind=scratch)
    drop_db(bind=scratch)
    assert tables(scratch) == set()


def test_app_startup_runs_the_migrations(monkeypatch):
    calls = []
    monkeypatch.setattr(app.main, "init_db", lambda: calls.append("init_db"))
    with TestClient(app.main.app) as client:
        assert client.get("/health").status_code == 200
    assert calls == ["init_db"]


def test_test_database_was_built_by_the_migrations(db_session):
    """conftest sets up the test database the way the app does."""
    assert version(engine) == [HEAD]
    with engine.connect() as conn:
        assert schema_differences(conn) == []
