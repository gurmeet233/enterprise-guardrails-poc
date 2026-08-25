"""
Unit tests proving each `*Service` actually records a Prometheus metric at
the same seam it writes its `GuardrailAuditLogRecord` — not just that the
metric objects exist. Metrics are module-level singletons shared across
the whole test session (see `backend/observability/metrics.py`'s
docstring), so every assertion here is a *delta* (before/after), never an
absolute value.
"""

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.interfaces.pii_detector import PIIDetector
from backend.interfaces.policy_engine import PolicyEngine
from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext
from backend.models.orm import Base
from backend.models.pii import PIIDetectionResult, PIIEntity
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest
from backend.observability.metrics import RISK_SCORE
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.pii_service import PIIService
from backend.services.policy_service import PolicyService

CONTEXT = GuardrailContext(request_id="req-1")


class _StubPolicyEngine(PolicyEngine):
    def __init__(self, decision: PolicyDecision) -> None:
        self._decision = decision

    async def evaluate(self, request: PolicyEvaluationRequest) -> PolicyDecision:
        return self._decision

    async def load_policies(self, category: str, rego_source: str) -> None:
        raise NotImplementedError

    def get_engine_name(self) -> str:
        return "opa-metrics-test"


class _StubPIIDetector(PIIDetector):
    def __init__(self, result: PIIDetectionResult) -> None:
        self._result = result

    async def detect(self, text: str) -> PIIDetectionResult:
        return self._result

    async def redact(self, text: str, entities: list[PIIEntity]) -> str:
        return text

    def get_detector_name(self) -> str:
        return "google-metrics-test"


def _make_repository() -> GuardrailAuditLogRepository:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return GuardrailAuditLogRepository(Session(bind=engine))


def _sample(name: str, labels: dict[str, str]) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


@pytest.mark.asyncio
async def test_policy_evaluate_records_verdict_and_latency_metrics() -> None:
    labels = {"stage": "policy", "provider": "opa-metrics-test", "verdict": "allow"}
    before = _sample("eagg_guardrail_verdict_total", labels)
    latency_count_before = _sample(
        "eagg_guardrail_stage_latency_seconds_count", {"stage": "policy", "provider": "opa-metrics-test"}
    )

    service = PolicyService(
        policy_engine=_StubPolicyEngine(PolicyDecision(verdict=Verdict.ALLOW, reason="ok")),
        audit_log_repository=_make_repository(),
    )
    await service.evaluate(PolicyEvaluationRequest(action="chat", resource="x"), CONTEXT)

    assert _sample("eagg_guardrail_verdict_total", labels) == before + 1
    assert (
        _sample("eagg_guardrail_stage_latency_seconds_count", {"stage": "policy", "provider": "opa-metrics-test"})
        == latency_count_before + 1
    )


@pytest.mark.asyncio
async def test_pii_scan_records_flag_verdict_metric() -> None:
    entity = PIIEntity(entity_type="SSN", text="1", start_offset=0, end_offset=1, confidence=0.9)
    labels = {"stage": "pii", "provider": "google-metrics-test", "verdict": "flag"}
    before = _sample("eagg_guardrail_verdict_total", labels)

    service = PIIService(
        pii_detector=_StubPIIDetector(PIIDetectionResult(entities=[entity], contains_pii=True)),
        audit_log_repository=_make_repository(),
    )
    await service.scan("text with an ssn", CONTEXT)

    assert _sample("eagg_guardrail_verdict_total", labels) == before + 1


def test_risk_score_metric_observes_value() -> None:
    count_before = _sample("eagg_risk_score_count", {})
    sum_before = _sample("eagg_risk_score_sum", {})

    RISK_SCORE.observe(0.75)

    assert _sample("eagg_risk_score_count", {}) == count_before + 1
    assert _sample("eagg_risk_score_sum", {}) == pytest.approx(sum_before + 0.75)
