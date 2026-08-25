"""
Unit tests for the generic `BaseRepository` CRUD primitives, exercised
through `AuditLogRepository` against an isolated in-memory SQLite session.
"""

from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.models.orm import AuditLog, Base
from backend.repositories.audit_log_repository import AuditLogRepository


def _make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(bind=engine)


def _make_audit_log(**overrides: object) -> AuditLog:
    defaults: dict = {
        "id": "log-1",
        "request_id": None,
        "actor": "-",
        "action": "create",
        "entity_type": "policy_pack",
        "entity_id": "pack-1",
        "details_json": "{}",
        "created_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return AuditLog(**defaults)


def test_create_and_get_round_trip() -> None:
    repo = AuditLogRepository(_make_session())
    created = repo.create(_make_audit_log())
    fetched = repo.get(created.id)
    assert fetched is not None
    assert fetched.action == "create"


def test_get_missing_returns_none() -> None:
    repo = AuditLogRepository(_make_session())
    assert repo.get("does-not-exist") is None


def test_list_returns_created_rows() -> None:
    repo = AuditLogRepository(_make_session())
    repo.create(_make_audit_log(id="log-1"))
    repo.create(_make_audit_log(id="log-2"))
    assert {row.id for row in repo.list()} == {"log-1", "log-2"}


def test_delete_removes_row() -> None:
    repo = AuditLogRepository(_make_session())
    created = repo.create(_make_audit_log())
    repo.delete(created)
    assert repo.get(created.id) is None
