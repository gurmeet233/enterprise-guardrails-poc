"""Domain models shared by `InputGuardrail` and `OutputGuardrail` implementations."""

from pydantic import BaseModel, Field

from backend.models.common import RiskLevel, Verdict


class GuardrailContext(BaseModel):
    """Request-scoped context passed to every guardrail check for auditing/decisioning."""

    request_id: str
    conversation_id: str | None = None
    user_id: str | None = None
    metadata: dict = Field(default_factory=dict)


class GuardrailFinding(BaseModel):
    category: str  # e.g. "prompt_injection", "jailbreak", "toxicity", "self_harm"
    risk_level: RiskLevel
    description: str
    confidence: float = Field(ge=0.0, le=1.0)


class GuardrailResult(BaseModel):
    verdict: Verdict
    guardrail_name: str
    findings: list[GuardrailFinding] = Field(default_factory=list)
    latency_ms: float | None = None
    # Aggregate 0.0 (safe) - 1.0 (critical) score, distinct from any single
    # finding's `confidence`. Optional because not every guardrail computes
    # one — `LlamaPromptGuardAdapter` currently doesn't.
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
