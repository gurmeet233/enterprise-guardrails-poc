"""Unit tests for the SQLAlchemy engine/session wiring in `backend.config.database`."""

from sqlalchemy.orm import Session

from backend.config.database import get_db, get_engine, get_session_factory


def test_get_engine_is_a_process_wide_singleton() -> None:
    assert get_engine() is get_engine()


def test_get_db_yields_a_working_session() -> None:
    db = next(get_db())
    assert isinstance(db, Session)
    db.close()


def test_session_factory_binds_to_the_shared_engine() -> None:
    session = get_session_factory()()
    assert session.get_bind() is get_engine()
    session.close()
