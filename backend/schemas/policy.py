"""Request/response schemas for the `/policies` endpoints."""

from pydantic import BaseModel

from backend.models.policy import PolicyDecision


class PolicyEvaluateRequestBody(BaseModel):
    action: str
    resource: str
    context: dict = {}
    subject: dict = {}
    category: str = "enterprise"


class PolicyEvaluateResponse(BaseModel):
    decision: PolicyDecision
