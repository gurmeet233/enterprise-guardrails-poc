"""Domain models for the `PIIDetector` interface (e.g. a Google Sensitive Data Protection-backed detector)."""

from enum import Enum

from pydantic import BaseModel, Field

from backend.models.common import RiskLevel


class PIIMaskMode(str, Enum):
    """How `PIIDetector.redact` neutralizes a detected entity's span."""

    MASK = "mask"  # partially obscure, e.g. keep the last few characters visible
    REDACT = "redact"  # remove the matched text entirely
    REPLACE = "replace"  # substitute a fixed placeholder string


class PIIEntity(BaseModel):
    entity_type: str  # e.g. "EMAIL", "PHONE", "SSN" — canonical categories, adapter-mapped
    text: str
    start_offset: int
    end_offset: int
    confidence: float = Field(ge=0.0, le=1.0)
    risk_level: RiskLevel = RiskLevel.NONE


class PIIDetectionResult(BaseModel):
    entities: list[PIIEntity] = Field(default_factory=list)
    contains_pii: bool = False
    # Set by `PIIService.scan`/`.redact` (timed around the `PIIDetector.detect`
    # call) — the detector itself doesn't know its own latency.
    latency_ms: float | None = None
