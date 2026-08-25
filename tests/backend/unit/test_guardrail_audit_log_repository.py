"""
Unit tests for `GuardrailAuditLogRepository`, exercised through the
generic `BaseRepository` CRUD primitives against an isolated in-memory
SQLite session — mirrors `test_repositories.py`'s pattern for `AuditLog`.
"""

from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.models.orm import Base, GuardrailAuditLogRecord
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository


def _make_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(bind=engine)


def _make_record(**overrides: object) -> GuardrailAuditLogRecord:
    defaults: dict = {
        "id": "audit-1",
        "request_id": "req-1",
        "stage": "input",
        "provider_name": "llama_prompt_guard",
        "verdict": "allow",
        "details_json": "{}",
        "created_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return GuardrailAuditLogRecord(**defaults)


def test_create_and_get_round_trip() -> None:
    repo = GuardrailAuditLogRepository(_make_session())
    created = repo.create(_make_record())
    fetched = repo.get(created.id)
    assert fetched is not None
    assert fetched.stage == "input"
    assert fetched.verdict == "allow"


def test_get_missing_returns_none() -> None:
    repo = GuardrailAuditLogRepository(_make_session())
    assert repo.get("does-not-exist") is None


def test_list_returns_created_rows() -> None:
    repo = GuardrailAuditLogRepository(_make_session())
    repo.create(_make_record(id="audit-1"))
    repo.create(_make_record(id="audit-2"))
    assert {row.id for row in repo.list()} == {"audit-1", "audit-2"}
