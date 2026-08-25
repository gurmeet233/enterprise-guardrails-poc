"""
Domain model for `GuardrailPipeline.run`'s return value — the raw
per-stage results the pipeline produced. `ChatService` is currently the
only caller; it shapes this into `ChatTrace`/`ChatResponse` and persists a
derived `RiskAssessment` row, but the pipeline itself stays unaware of
either of those API-facing concerns.
"""

from pydantic import BaseModel

from backend.models.guardrail import GuardrailResult
from backend.models.pii import PIIDetectionResult
from backend.models.policy import PolicyDecision


class PipelineRunResult(BaseModel):
    reply: str
    model: str
    input_guardrail: GuardrailResult | None = None
    policy_decision: PolicyDecision | None = None
    pii_detection: PIIDetectionResult | None = None
    output_guardrail: GuardrailResult | None = None
    # `LLMResponse.latency_ms` isn't otherwise exposed on this result — the
    # LLM stage is mandatory (never `None`), unlike the four optional ones.
    llm_latency_ms: float | None = None
    # The action `IntentClassifierService` classified `resource` as, fed to
    # `PolicyEvaluationRequest.action` — "chat_completion" if classification
    # is disabled/unconfigured/failed, exactly the constant every request
    # used to send before this existed.
    detected_action: str = "chat_completion"
