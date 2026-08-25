"""Audit trail endpoints — who did what, to which resource, and when."""

from fastapi import APIRouter, Depends, Query, status

from backend.config.dependencies import get_audit_log_service
from backend.schemas.audit_log import AuditLogCreate, AuditLogRead
from backend.schemas.common import NOT_FOUND_RESPONSE
from backend.services.audit_log_service import AuditLogService

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])


@router.get("", response_model=list[AuditLogRead])
async def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    actor: str | None = Query(default=None),
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    service: AuditLogService = Depends(get_audit_log_service),
) -> list[AuditLogRead]:
    return service.list_logs(limit=limit, offset=offset, actor=actor, action=action, entity_type=entity_type)


@router.get("/{log_id}", response_model=AuditLogRead, responses=NOT_FOUND_RESPONSE)
async def get_audit_log(
    log_id: str,
    service: AuditLogService = Depends(get_audit_log_service),
) -> AuditLogRead:
    return service.get_log(log_id)


@router.post("", response_model=AuditLogRead, status_code=status.HTTP_201_CREATED)
async def create_audit_log(
    payload: AuditLogCreate,
    service: AuditLogService = Depends(get_audit_log_service),
) -> AuditLogRead:
    return service.create_log(payload)
