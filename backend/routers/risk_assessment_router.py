"""Risk assessment endpoints — persisted per-request risk scores.

No scoring logic lives here; that arrives with the guardrail pipeline.
This is the storage/retrieval surface a future risk dashboard reads from.
"""

from fastapi import APIRouter, Depends, Query, status

from backend.config.dependencies import get_risk_assessment_service
from backend.schemas.common import NOT_FOUND_RESPONSE
from backend.schemas.risk_assessment import RiskAssessmentCreate, RiskAssessmentRead
from backend.services.risk_assessment_service import RiskAssessmentService

router = APIRouter(prefix="/risk-assessments", tags=["risk-assessments"])


@router.get("", response_model=list[RiskAssessmentRead])
async def list_risk_assessments(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    risk_level: str | None = Query(default=None, description="none | low | medium | high | critical"),
    category: str | None = Query(default=None),
    service: RiskAssessmentService = Depends(get_risk_assessment_service),
) -> list[RiskAssessmentRead]:
    return service.list_assessments(limit=limit, offset=offset, risk_level=risk_level, category=category)


@router.get("/{assessment_id}", response_model=RiskAssessmentRead, responses=NOT_FOUND_RESPONSE)
async def get_risk_assessment(
    assessment_id: str,
    service: RiskAssessmentService = Depends(get_risk_assessment_service),
) -> RiskAssessmentRead:
    return service.get_assessment(assessment_id)


@router.post("", response_model=RiskAssessmentRead, status_code=status.HTTP_201_CREATED)
async def create_risk_assessment(
    payload: RiskAssessmentCreate,
    service: RiskAssessmentService = Depends(get_risk_assessment_service),
) -> RiskAssessmentRead:
    return service.create_assessment(payload)
