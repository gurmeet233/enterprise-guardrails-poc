"""
Unit tests for `GuardrailAuditLogQueryService`: verifies it lists/gets
`GuardrailAuditLogRecord` rows as `GuardrailAuditLogRead` schemas (parsing
`details_json`) and raises `ResourceNotFoundError` for a missing id —
mirrors `test_repositories.py`'s / `AuditLogService`'s pattern.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.models.orm import Base, GuardrailAuditLogRecord
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.guardrail_audit_log_query_service import GuardrailAuditLogQueryService
from backend.utils.exceptions import ResourceNotFoundError


def _make_service() -> GuardrailAuditLogQueryService:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return GuardrailAuditLogQueryService(GuardrailAuditLogRepository(Session(bind=engine)))


def _make_record(**overrides: object) -> GuardrailAuditLogRecord:
    defaults: dict = {
        "id": "audit-1",
        "request_id": "req-1",
        "stage": "input",
        "provider_name": "llama_prompt_guard",
        "verdict": "allow",
        "details_json": '{"findings": []}',
        "created_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return GuardrailAuditLogRecord(**defaults)


def test_list_logs_parses_details_json() -> None:
    service = _make_service()
    service._repository.create(_make_record())

    logs = service.list_logs()

    assert len(logs) == 1
    assert logs[0].stage == "input"
    assert logs[0].verdict == "allow"
    assert logs[0].details == {"findings": []}


def test_get_log_returns_matching_row() -> None:
    service = _make_service()
    service._repository.create(_make_record(id="audit-1"))

    log = service.get_log("audit-1")

    assert log.id == "audit-1"
    assert log.provider_name == "llama_prompt_guard"


def test_get_log_missing_raises_resource_not_found() -> None:
    service = _make_service()

    with pytest.raises(ResourceNotFoundError):
        service.get_log("does-not-exist")


def test_list_logs_orders_most_recent_first() -> None:
    service = _make_service()
    service._repository.create(_make_record(id="audit-1", created_at=datetime(2024, 1, 1, tzinfo=UTC)))
    service._repository.create(_make_record(id="audit-2", created_at=datetime(2024, 1, 2, tzinfo=UTC)))

    logs = service.list_logs()

    assert [log.id for log in logs] == ["audit-2", "audit-1"]
