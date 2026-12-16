"""
Alembic environment: how migrations connect to the database.

Two ways in:
- The app (app/database_init.py, at startup) passes its own open connection in
  config.attributes["connection"]. It has already taken the migration lock and checked
  the database, so this file only runs the migrations on that connection.
- The alembic command line (e.g. `alembic revision --autogenerate`) passes nothing.
  This file then connects to settings.DATABASE_URL, the app's own database, and takes
  the same lock, so it never runs at the same time as an app startup.
"""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, text

from app.core.config import settings
from app.database_init import MIGRATION_LOCK_KEY, metadata

config = context.config

# Logging setup for the command line only; the app keeps its own logging.
if config.config_file_name is not None and "connection" not in config.attributes:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: write the SQL out instead of running it."""
    context.configure(url=settings.DATABASE_URL, target_metadata=metadata,
                      literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(settings.DATABASE_URL)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=metadata)
            with context.begin_transaction():
                # Held until this transaction ends (see app/database_init.py)
                connection.execute(text("SELECT pg_advisory_xact_lock(:key)"),
                                   {"key": MIGRATION_LOCK_KEY})
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
