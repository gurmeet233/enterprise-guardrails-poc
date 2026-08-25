"""Request/response schemas for the `/guardrails` inspection endpoints."""

from pydantic import BaseModel

from backend.models.guardrail import GuardrailResult


class GuardrailCheckRequest(BaseModel):
    text: str
    conversation_id: str | None = None


class GuardrailCheckResponse(BaseModel):
    direction: str  # "input" | "output"
    result: GuardrailResult
