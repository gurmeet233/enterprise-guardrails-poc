"""
Guardrail audit log endpoints — read-only. Rows are written internally by
`GuardrailService`/`PolicyService`/`PIIService`/`LLMService`, one per stage
per request (stage=input|pii|policy|llm|output), never submitted by a
client. This is the "audit every evaluation" trail the dashboard's
recent-requests table reads from — distinct from `/audit-logs`, which
covers who-did-what-to-which-resource admin actions unrelated to any one
guardrail pipeline run.
"""

from fastapi import APIRouter, Depends, Query

from backend.config.dependencies import get_guardrail_audit_log_query_service
from backend.schemas.common import NOT_FOUND_RESPONSE
from backend.schemas.guardrail_audit_log import GuardrailAuditLogRead
from backend.services.guardrail_audit_log_query_service import GuardrailAuditLogQueryService

router = APIRouter(prefix="/guardrail-audit-logs", tags=["guardrail-audit-logs"])


@router.get("", response_model=list[GuardrailAuditLogRead])
async def list_guardrail_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    stage: str | None = Query(default=None, description="input | pii | policy | llm | output"),
    verdict: str | None = Query(default=None),
    provider_name: str | None = Query(default=None),
    service: GuardrailAuditLogQueryService = Depends(get_guardrail_audit_log_query_service),
) -> list[GuardrailAuditLogRead]:
    return service.list_logs(
        limit=limit, offset=offset, stage=stage, verdict=verdict, provider_name=provider_name
    )


@router.get("/{log_id}", response_model=GuardrailAuditLogRead, responses=NOT_FOUND_RESPONSE)
async def get_guardrail_audit_log(
    log_id: str,
    service: GuardrailAuditLogQueryService = Depends(get_guardrail_audit_log_query_service),
) -> GuardrailAuditLogRead:
    return service.get_log(log_id)
