"""Domain models for the `PolicyEngine` interface (e.g. an OPA/Rego-backed engine)."""

from pydantic import BaseModel, Field

from backend.models.common import Verdict


class PolicyEvaluationRequest(BaseModel):
    """A subject/action/resource triple plus arbitrary context, mirroring the shape
    most policy engines (OPA included) expect as evaluation input.

    `category` selects which policy pack/vertical (e.g. "healthcare", "hr",
    "financial", "enterprise") governs this request.
    """

    subject: dict = Field(default_factory=dict)
    action: str
    resource: str
    context: dict = Field(default_factory=dict)
    category: str = "enterprise"


class PolicyRuleMatch(BaseModel):
    rule_id: str
    description: str


class PolicyDecision(BaseModel):
    verdict: Verdict
    matched_rules: list[PolicyRuleMatch] = Field(default_factory=list)
    reason: str | None = None
    # Set by `PolicyService.evaluate` (timed around the `PolicyEngine.evaluate`
    # call) — the engine itself doesn't know its own latency.
    latency_ms: float | None = None
