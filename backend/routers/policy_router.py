"""Policy evaluation endpoint — check an action/resource pair against the configured policy engine."""

import uuid

from fastapi import APIRouter, Depends

from backend.config.dependencies import get_policy_service
from backend.models.guardrail import GuardrailContext
from backend.models.policy import PolicyEvaluationRequest
from backend.schemas.policy import PolicyEvaluateRequestBody, PolicyEvaluateResponse
from backend.services.policy_service import PolicyService

router = APIRouter(prefix="/policies", tags=["policies"])


@router.post("/evaluate", response_model=PolicyEvaluateResponse)
async def evaluate_policy(
    body: PolicyEvaluateRequestBody,
    policy_service: PolicyService = Depends(get_policy_service),
) -> PolicyEvaluateResponse:
    request = PolicyEvaluationRequest(
        subject=body.subject,
        action=body.action,
        resource=body.resource,
        context=body.context,
        category=body.category,
    )
    context = GuardrailContext(request_id=str(uuid.uuid4()))
    decision = await policy_service.evaluate(request, context)
    return PolicyEvaluateResponse(decision=decision)
