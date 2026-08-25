"""Standalone guardrail inspection endpoints — check text without going through the full chat flow."""

import uuid

from fastapi import APIRouter, Depends

from backend.config.dependencies import get_guardrail_service
from backend.models.guardrail import GuardrailContext
from backend.schemas.guardrail import GuardrailCheckRequest, GuardrailCheckResponse
from backend.services.guardrail_service import GuardrailService

router = APIRouter(prefix="/guardrails", tags=["guardrails"])


@router.post("/input", response_model=GuardrailCheckResponse)
async def check_input_guardrail(
    request: GuardrailCheckRequest,
    guardrail_service: GuardrailService = Depends(get_guardrail_service),
) -> GuardrailCheckResponse:
    context = GuardrailContext(request_id=str(uuid.uuid4()), conversation_id=request.conversation_id)
    result = await guardrail_service.check_input(request.text, context)
    return GuardrailCheckResponse(direction="input", result=result)


@router.post("/output", response_model=GuardrailCheckResponse)
async def check_output_guardrail(
    request: GuardrailCheckRequest,
    guardrail_service: GuardrailService = Depends(get_guardrail_service),
) -> GuardrailCheckResponse:
    context = GuardrailContext(request_id=str(uuid.uuid4()), conversation_id=request.conversation_id)
    result = await guardrail_service.check_output(request.text, context)
    return GuardrailCheckResponse(direction="output", result=result)
