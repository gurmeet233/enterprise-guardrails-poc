"""Domain models for the `ValidationEngine` interface (e.g. a Promptfoo-backed engine)."""

from pydantic import BaseModel, Field

from backend.models.common import Verdict


class ValidationRequest(BaseModel):
    prompt: str
    expected_behavior: str | None = None
    test_suite_id: str | None = None
    metadata: dict = Field(default_factory=dict)


class ValidationIssue(BaseModel):
    check_name: str
    message: str


class ValidationResult(BaseModel):
    verdict: Verdict
    issues: list[ValidationIssue] = Field(default_factory=list)
    score: float | None = None
