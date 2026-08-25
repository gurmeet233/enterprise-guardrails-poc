"""
Request/response schemas for the `/risk-assessments` endpoints.

`details` is a plain `dict` at the API boundary; the service layer (de)
serializes it to `RiskAssessment.details_json`.
"""

from datetime import datetime

from pydantic import BaseModel, Field

from backend.models.common import RiskLevel


class RiskAssessmentCreate(BaseModel):
    request_id: str
    conversation_id: str | None = None
    risk_level: RiskLevel
    risk_score: float = Field(ge=0.0, le=1.0, default=0.0)
    category: str | None = None
    details: dict = {}


class RiskAssessmentRead(BaseModel):
    id: str
    request_id: str
    conversation_id: str | None
    risk_level: RiskLevel
    risk_score: float
    category: str | None
    details: dict
    created_at: datetime
