"""
Unit tests for `PIIService`: verifies it delegates to the configured
`PIIDetector`, writes a `GuardrailAuditLogRecord` for every scan/redact
call (allow when clean, flag when PII is found), and raises
`AdapterNotConfiguredError` when no detector is wired.
"""

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.interfaces.pii_detector import PIIDetector
from backend.models.common import RiskLevel
from backend.models.guardrail import GuardrailContext
from backend.models.orm import Base
from backend.models.pii import PIIDetectionResult, PIIEntity
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.pii_service import PIIService
from backend.utils.exceptions import AdapterNotConfiguredError

CONTEXT = GuardrailContext(request_id="req-1")


class _StubPIIDetector(PIIDetector):
    def __init__(self, result: PIIDetectionResult, redacted_text: str = "") -> None:
        self._result = result
        self._redacted_text = redacted_text

    async def detect(self, text: str) -> PIIDetectionResult:
        return self._result

    async def redact(self, text: str, entities: list[PIIEntity]) -> str:
        return self._redacted_text

    def get_detector_name(self) -> str:
        return "google_sensitive_data_protection"


def _make_repository() -> GuardrailAuditLogRepository:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return GuardrailAuditLogRepository(Session(bind=engine))


@pytest.mark.asyncio
async def test_scan_clean_text_records_allow_verdict() -> None:
    repository = _make_repository()
    service = PIIService(
        pii_detector=_StubPIIDetector(PIIDetectionResult(entities=[], contains_pii=False)),
        audit_log_repository=repository,
    )

    result = await service.scan("nothing sensitive", CONTEXT)

    assert result.contains_pii is False
    rows = repository.list()
    assert len(rows) == 1
    assert rows[0].stage == "pii"
    assert rows[0].verdict == "allow"


@pytest.mark.asyncio
async def test_scan_with_pii_records_flag_verdict_and_entities() -> None:
    repository = _make_repository()
    entity = PIIEntity(
        entity_type="SSN", text="123-45-6789", start_offset=0, end_offset=11,
        confidence=0.9, risk_level=RiskLevel.CRITICAL,
    )
    service = PIIService(
        pii_detector=_StubPIIDetector(PIIDetectionResult(entities=[entity], contains_pii=True)),
        audit_log_repository=repository,
    )

    result = await service.scan("123-45-6789", CONTEXT)

    assert result.contains_pii is True
    rows = repository.list()
    assert rows[0].verdict == "flag"
    details = json.loads(rows[0].details_json)
    assert details["entities"][0]["entity_type"] == "SSN"


@pytest.mark.asyncio
async def test_redact_returns_masked_text_and_records_one_audit_row() -> None:
    repository = _make_repository()
    entity = PIIEntity(
        entity_type="EMAIL", text="a@b.com", start_offset=0, end_offset=7, confidence=0.9
    )
    service = PIIService(
        pii_detector=_StubPIIDetector(
            PIIDetectionResult(entities=[entity], contains_pii=True), redacted_text="[REDACTED]"
        ),
        audit_log_repository=repository,
    )

    redacted_text, result = await service.redact("a@b.com", CONTEXT)

    assert redacted_text == "[REDACTED]"
    assert len(result.entities) == 1
    assert len(repository.list()) == 1


@pytest.mark.asyncio
async def test_scan_attaches_latency_ms_timed_around_detect_call() -> None:
    repository = _make_repository()
    service = PIIService(
        pii_detector=_StubPIIDetector(PIIDetectionResult(entities=[], contains_pii=False)),
        audit_log_repository=repository,
    )

    result = await service.scan("nothing sensitive", CONTEXT)

    # The detector itself never sets latency_ms — PIIService attaches it,
    # timed around the detect() call, via model_copy.
    assert result.latency_ms is not None and result.latency_ms >= 0
    assert json.loads(repository.list()[0].details_json)["latency_ms"] == result.latency_ms


@pytest.mark.asyncio
async def test_scan_without_configured_detector_raises() -> None:
    service = PIIService(pii_detector=None, audit_log_repository=_make_repository())

    with pytest.raises(AdapterNotConfiguredError):
        await service.scan("hello", CONTEXT)


@pytest.mark.asyncio
async def test_redact_without_configured_detector_raises() -> None:
    service = PIIService(pii_detector=None, audit_log_repository=_make_repository())

    with pytest.raises(AdapterNotConfiguredError):
        await service.redact("hello", CONTEXT)
