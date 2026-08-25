"""Request/response schemas for the `/chat` endpoints."""

from pydantic import BaseModel, Field

from backend.models.common import RiskLevel
from backend.models.guardrail import GuardrailResult
from backend.models.pii import PIIDetectionResult
from backend.models.policy import PolicyDecision


class ChatMessageIn(BaseModel):
    role: str = Field(description='"user" or "assistant"')
    content: str


class ChatRequest(BaseModel):
    conversation_id: str | None = None
    messages: list[ChatMessageIn]
    model: str | None = Field(default=None, description="Overrides LLM_MODEL for this call")
    # Selects which policy pack/vertical governs this request — mirrors
    # `PolicyEvaluationRequest.category` (healthcare | hr | financial | enterprise).
    category: str | None = Field(default=None, description="Industry/vertical for policy evaluation")


class ChatTrace(BaseModel):
    """Per-stage guardrail results, returned alongside the answer for transparency/audit.

    Powers the dashboard's Explainability panel: `input_guardrail`/
    `output_guardrail`/`policy_decision`/`pii_detection` each carry their
    own `latency_ms` (and guardrail findings carry `confidence`); the LLM
    stage's latency is `llm_latency_ms` below since it has no `*Result`
    object of its own in this trace.
    """

    input_guardrail: GuardrailResult | None = None
    policy_decision: PolicyDecision | None = None
    pii_detection: PIIDetectionResult | None = None
    output_guardrail: GuardrailResult | None = None
    llm_latency_ms: float | None = None
    # The action classified for policy evaluation (see `IntentClassifierService`)
    # — "chat_completion" if classification is disabled/unconfigured/failed.
    detected_action: str = "chat_completion"


class ChatResponse(BaseModel):
    conversation_id: str
    # Correlates this call to its `GuardrailAuditLogRecord` rows (one per
    # stage, all sharing this `request_id`) — the dashboard's "Audit ID".
    request_id: str
    reply: str
    model: str
    risk_score: float = Field(ge=0.0, le=1.0)
    risk_level: RiskLevel
    # Total wall-clock time for the whole pipeline run (all stages +
    # network calls) — distinct from the per-stage `latency_ms` values
    # already on `GuardrailResult` inside `trace`.
    latency_ms: float
    trace: ChatTrace
