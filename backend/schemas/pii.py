"""Request/response schemas for the `/pii` inspection endpoints."""

from pydantic import BaseModel

from backend.models.pii import PIIDetectionResult


class PIIScanRequest(BaseModel):
    text: str
    conversation_id: str | None = None


class PIIScanResponse(BaseModel):
    result: PIIDetectionResult


class PIIRedactRequest(BaseModel):
    text: str
    conversation_id: str | None = None


class PIIRedactResponse(BaseModel):
    redacted_text: str
    entities_found: int
