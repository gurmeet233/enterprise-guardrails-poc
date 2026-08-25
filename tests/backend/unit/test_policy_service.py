"""
Unit tests for `PolicyService.evaluate`: verifies it delegates to the
configured `PolicyEngine`, writes a `GuardrailAuditLogRecord` (stage=policy)
for every verdict, and raises `PolicyDenialError`/`PolicyEscalationError`
on `Verdict.BLOCK`/`ESCALATE` respectively — every other verdict (allow/
redact/log_only) passes through, mirroring `test_guardrail_service.py`.
"""

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.interfaces.policy_engine import PolicyEngine
from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext
from backend.models.orm import Base
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest, PolicyRuleMatch
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.policy_service import PolicyService
from backend.utils.exceptions import AdapterNotConfiguredError, PolicyDenialError, PolicyEscalationError

CONTEXT = GuardrailContext(request_id="req-1")
REQUEST = PolicyEvaluationRequest(action="export", resource="phi_record", category="healthcare")


class _StubPolicyEngine(PolicyEngine):
    def __init__(self, decision: PolicyDecision) -> None:
        self._decision = decision

    async def evaluate(self, request: PolicyEvaluationRequest) -> PolicyDecision:
        return self._decision

    async def load_policies(self, category: str, rego_source: str) -> None:
        raise NotImplementedError

    def get_engine_name(self) -> str:
        return "opa"


def _make_repository() -> GuardrailAuditLogRepository:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return GuardrailAuditLogRepository(Session(bind=engine))


@pytest.mark.asyncio
async def test_evaluate_allows_and_records_audit_log() -> None:
    repository = _make_repository()
    decision = PolicyDecision(verdict=Verdict.ALLOW, reason="no matching rule")
    service = PolicyService(policy_engine=_StubPolicyEngine(decision), audit_log_repository=repository)

    returned = await service.evaluate(REQUEST, CONTEXT)

    # Not `is decision` — `evaluate` attaches `latency_ms` via `model_copy`,
    # so the returned object is a distinct instance with the same decision.
    assert returned.verdict == decision.verdict
    assert returned.reason == decision.reason
    assert returned.latency_ms is not None and returned.latency_ms >= 0
    rows = repository.list()
    assert len(rows) == 1
    assert rows[0].stage == "policy"
    assert rows[0].verdict == "allow"
    assert rows[0].provider_name == "opa"
    assert rows[0].request_id == "req-1"


@pytest.mark.asyncio
async def test_evaluate_blocks_and_still_records_audit_log() -> None:
    repository = _make_repository()
    decision = PolicyDecision(
        verdict=Verdict.BLOCK,
        matched_rules=[PolicyRuleMatch(rule_id="hc-block-phi-export", description="blocks PHI export")],
        reason="blocked by healthcare policy",
    )
    service = PolicyService(policy_engine=_StubPolicyEngine(decision), audit_log_repository=repository)

    with pytest.raises(PolicyDenialError) as exc_info:
        await service.evaluate(REQUEST, CONTEXT)

    assert exc_info.value.details["matched_rules"][0]["rule_id"] == "hc-block-phi-export"
    rows = repository.list()
    assert len(rows) == 1
    assert rows[0].verdict == "block"
    assert json.loads(rows[0].details_json)["reason"] == "blocked by healthcare policy"


@pytest.mark.parametrize("verdict", [Verdict.REDACT, Verdict.LOG_ONLY])
@pytest.mark.asyncio
async def test_evaluate_passes_through_non_block_non_escalate_verdicts(verdict: Verdict) -> None:
    repository = _make_repository()
    decision = PolicyDecision(verdict=verdict, reason="test")
    service = PolicyService(policy_engine=_StubPolicyEngine(decision), audit_log_repository=repository)

    returned = await service.evaluate(REQUEST, CONTEXT)

    assert returned.verdict == verdict
    assert repository.list()[0].verdict == verdict.value


@pytest.mark.asyncio
async def test_evaluate_escalates_and_still_records_audit_log() -> None:
    repository = _make_repository()
    decision = PolicyDecision(
        verdict=Verdict.ESCALATE,
        matched_rules=[PolicyRuleMatch(rule_id="hc-escalate-prescribe", description="needs sign-off")],
        reason="escalated by healthcare policy",
    )
    service = PolicyService(policy_engine=_StubPolicyEngine(decision), audit_log_repository=repository)

    with pytest.raises(PolicyEscalationError) as exc_info:
        await service.evaluate(REQUEST, CONTEXT)

    assert exc_info.value.details["matched_rules"][0]["rule_id"] == "hc-escalate-prescribe"
    rows = repository.list()
    assert len(rows) == 1
    assert rows[0].verdict == "escalate"
    assert json.loads(rows[0].details_json)["reason"] == "escalated by healthcare policy"


@pytest.mark.asyncio
async def test_evaluate_attaches_latency_ms_timed_around_engine_call() -> None:
    repository = _make_repository()
    decision = PolicyDecision(verdict=Verdict.ALLOW, reason="ok")
    service = PolicyService(policy_engine=_StubPolicyEngine(decision), audit_log_repository=repository)

    returned = await service.evaluate(REQUEST, CONTEXT)

    # The engine itself never sets latency_ms — PolicyService attaches it,
    # timed around the evaluate() call, via model_copy.
    assert returned.latency_ms is not None and returned.latency_ms >= 0
    assert json.loads(repository.list()[0].details_json)["latency_ms"] == returned.latency_ms


@pytest.mark.asyncio
async def test_evaluate_without_configured_engine_raises() -> None:
    service = PolicyService(policy_engine=None, audit_log_repository=_make_repository())

    with pytest.raises(AdapterNotConfiguredError):
        await service.evaluate(REQUEST, CONTEXT)
