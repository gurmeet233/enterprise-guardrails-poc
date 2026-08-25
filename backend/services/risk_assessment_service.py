"""
`RiskAssessmentService` — CRUD orchestration for persisted risk scores.

No risk *scoring* logic lives here — that arrives with the guardrail
pipeline implementation. This only persists/retrieves whatever score a
caller submits. No update/delete — an assessment is a point-in-time
record, not a mutable resource.
"""

import json
import uuid
from datetime import UTC, datetime

from backend.models.common import RiskLevel
from backend.models.orm import RiskAssessment
from backend.repositories.risk_assessment_repository import RiskAssessmentRepository
from backend.schemas.risk_assessment import RiskAssessmentCreate, RiskAssessmentRead
from backend.utils.exceptions import ResourceNotFoundError


class RiskAssessmentService:
    def __init__(self, repository: RiskAssessmentRepository) -> None:
        self._repository = repository

    def list_assessments(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        risk_level: str | None = None,
        category: str | None = None,
    ) -> list[RiskAssessmentRead]:
        rows = self._repository.list(limit=limit, offset=offset, risk_level=risk_level, category=category)
        return [self._to_schema(row) for row in rows]

    def get_assessment(self, assessment_id: str) -> RiskAssessmentRead:
        row = self._repository.get(assessment_id)
        if row is None:
            raise ResourceNotFoundError(f"RiskAssessment '{assessment_id}' not found")
        return self._to_schema(row)

    def create_assessment(self, payload: RiskAssessmentCreate) -> RiskAssessmentRead:
        row = RiskAssessment(
            id=str(uuid.uuid4()),
            request_id=payload.request_id,
            conversation_id=payload.conversation_id,
            risk_level=payload.risk_level.value,
            risk_score=payload.risk_score,
            category=payload.category,
            details_json=json.dumps(payload.details),
            created_at=datetime.now(UTC),
        )
        return self._to_schema(self._repository.create(row))

    @staticmethod
    def _to_schema(row: RiskAssessment) -> RiskAssessmentRead:
        return RiskAssessmentRead(
            id=row.id,
            request_id=row.request_id,
            conversation_id=row.conversation_id,
            risk_level=RiskLevel(row.risk_level),
            risk_score=row.risk_score,
            category=row.category,
            details=json.loads(row.details_json),
            created_at=row.created_at,
        )
