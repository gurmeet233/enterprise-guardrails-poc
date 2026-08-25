"""Standalone PII/PHI inspection endpoints — scan or redact text without going through the full chat flow."""

import uuid

from fastapi import APIRouter, Depends

from backend.config.dependencies import get_pii_service
from backend.models.guardrail import GuardrailContext
from backend.schemas.pii import PIIRedactRequest, PIIRedactResponse, PIIScanRequest, PIIScanResponse
from backend.services.pii_service import PIIService

router = APIRouter(prefix="/pii", tags=["pii"])


@router.post("/scan", response_model=PIIScanResponse)
async def scan_pii(
    request: PIIScanRequest,
    pii_service: PIIService = Depends(get_pii_service),
) -> PIIScanResponse:
    context = GuardrailContext(request_id=str(uuid.uuid4()), conversation_id=request.conversation_id)
    result = await pii_service.scan(request.text, context)
    return PIIScanResponse(result=result)


@router.post("/redact", response_model=PIIRedactResponse)
async def redact_pii(
    request: PIIRedactRequest,
    pii_service: PIIService = Depends(get_pii_service),
) -> PIIRedactResponse:
    context = GuardrailContext(request_id=str(uuid.uuid4()), conversation_id=request.conversation_id)
    redacted_text, result = await pii_service.redact(request.text, context)
    return PIIRedactResponse(redacted_text=redacted_text, entities_found=len(result.entities))
