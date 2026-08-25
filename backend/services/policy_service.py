"""`PolicyService` — exposes policy evaluation as a standalone capability."""

import time

from backend.interfaces.policy_engine import PolicyEngine
from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.guardrail_stage_recorder import GuardrailStageRecorder
from backend.utils.exceptions import AdapterNotConfiguredError, PolicyDenialError, PolicyEscalationError


class PolicyService(GuardrailStageRecorder):
    def __init__(
        self,
        policy_engine: PolicyEngine | None,
        audit_log_repository: GuardrailAuditLogRepository,
    ) -> None:
        self._policy_engine = policy_engine
        self._audit_log_repository = audit_log_repository

    def is_configured(self) -> bool:
        return self._policy_engine is not None

    async def evaluate(self, request: PolicyEvaluationRequest, context: GuardrailContext) -> PolicyDecision:
        engine = self._require_engine()

        start = time.perf_counter()
        decision = await engine.evaluate(request)
        latency_ms = (time.perf_counter() - start) * 1000
        # The engine itself doesn't measure its own latency — attached here,
        # at the one place that times the call, rather than in every adapter.
        decision = decision.model_copy(update={"latency_ms": latency_ms})

        self._record_decision(request=request, decision=decision, context=context)

        if decision.verdict == Verdict.BLOCK:
            raise PolicyDenialError(
                "Request blocked by policy engine",
                details={
                    "category": request.category,
                    "matched_rules": [rule.model_dump() for rule in decision.matched_rules],
                    "reason": decision.reason,
                    "latency_ms": latency_ms,
                },
            )
        if decision.verdict == Verdict.ESCALATE:
            raise PolicyEscalationError(
                "Request escalated for human review by policy engine",
                details={
                    "category": request.category,
                    "matched_rules": [rule.model_dump() for rule in decision.matched_rules],
                    "reason": decision.reason,
                    "latency_ms": latency_ms,
                },
            )
        return decision

    def _require_engine(self) -> PolicyEngine:
        if self._policy_engine is None:
            raise AdapterNotConfiguredError("No PolicyEngine adapter is configured")
        return self._policy_engine

    def _record_decision(
        self, *, request: PolicyEvaluationRequest, decision: PolicyDecision, context: GuardrailContext
    ) -> None:
        self._record_stage(
            stage="policy",
            provider_name=self._policy_engine.get_engine_name() if self._policy_engine else "none",
            verdict=decision.verdict.value,
            latency_ms=decision.latency_ms,
            details={
                "category": request.category,
                "action": request.action,
                "resource": request.resource,
                "matched_rules": [rule.model_dump() for rule in decision.matched_rules],
                "reason": decision.reason,
                "latency_ms": decision.latency_ms,
            },
            context=context,
        )
