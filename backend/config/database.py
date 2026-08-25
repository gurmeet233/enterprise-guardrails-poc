"""
SQLAlchemy engine/session wiring for SQLite.

Single place that turns `Settings.database_url` into a live `Engine` and a
`Session` factory. Routers/services never import this module directly —
they depend on `get_db()` via FastAPI `Depends`, so a future swap to a
different database only touches this file plus `config/settings.py`.

Schema itself is owned by Alembic (`backend/alembic/`); see `backend/main.py`
for the dev/test convenience fallback that also calls `Base.metadata.create_all`.
"""

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config.settings import Settings, get_settings
from backend.models.orm import Base

__all__ = ["Base", "ensure_sqlite_directory", "get_db", "get_engine", "get_session_factory"]


def ensure_sqlite_directory(database_url: str) -> None:
    """Creates the parent directory of a `sqlite:///relative/path.db` URL if missing.

    SQLite raises `unable to open database file` rather than creating the
    directory itself, and this app is run from different working directories
    (bare `uvicorn`, Docker, pytest, `alembic`) where the target directory may
    not exist yet. `backend/alembic/env.py` calls this too, since Alembic
    connects independently of `get_engine()`.
    """
    if not database_url.startswith("sqlite"):
        return
    db_path = urlparse(database_url).path.lstrip("/")
    if not db_path or db_path == ":memory:":
        return
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)


def _build_engine(settings: Settings) -> Engine:
    ensure_sqlite_directory(settings.database_url)
    if not settings.database_url.startswith("sqlite"):
        return create_engine(settings.database_url)

    # `check_same_thread=False` alone isn't enough once DB calls can run in
    # a worker thread (see `run_in_threadpool` use in
    # `backend.services.guardrail_stage_recorder`): SQLAlchemy's default
    # SQLite pool hands a *different* connection to each new thread
    # (`SingletonThreadPool`), and for a `:memory:` URL that means a
    # completely separate, un-migrated database. `StaticPool` shares the
    # one underlying connection across every thread instead, which is the
    # pattern SQLAlchemy's own docs recommend for multi-threaded SQLite
    # access. SQLite serializes writes at the file level regardless, so
    # this doesn't trade away real write concurrency — it only matters for
    # this dev/test-convenience database (see this module's docstring).
    return create_engine(
        settings.database_url,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Process-wide engine, built lazily from the current `Settings`."""
    global _engine
    if _engine is None:
        _engine = _build_engine(get_settings())
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), autoflush=False, autocommit=False)
    return _session_factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a request-scoped `Session`, closed afterward."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
