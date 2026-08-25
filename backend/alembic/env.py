"""
Alembic environment.

`sqlalchemy.url` in `alembic.ini` is a placeholder — the real value always
comes from `Settings.database_url` (i.e. `DATABASE_URL` / `.env`) so the
connection string has exactly one source of truth, whether the app runs
via `uvicorn` or a migration runs via `alembic upgrade head`.
"""

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# `backend/alembic/env.py` -> repo root is two levels up; needed so `import
# backend.*` resolves regardless of which directory `alembic` is invoked from.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.config.database import ensure_sqlite_directory  # noqa: E402
from backend.config.settings import get_settings  # noqa: E402
from backend.models.orm import Base  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

_database_url = get_settings().database_url
ensure_sqlite_directory(_database_url)
config.set_main_option("sqlalchemy.url", _database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
