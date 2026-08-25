"""
Request log endpoints — read-only. Rows are written internally by
`LoggingMiddleware` for every request, never submitted by a client.
"""

from fastapi import APIRouter, Depends, Query

from backend.config.dependencies import get_request_log_service
from backend.schemas.common import NOT_FOUND_RESPONSE
from backend.schemas.request_log import RequestLogRead
from backend.services.request_log_service import RequestLogService

router = APIRouter(prefix="/request-logs", tags=["request-logs"])


@router.get("", response_model=list[RequestLogRead])
async def list_request_logs(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    method: str | None = Query(default=None),
    status_code: int | None = Query(default=None),
    service: RequestLogService = Depends(get_request_log_service),
) -> list[RequestLogRead]:
    return service.list_logs(limit=limit, offset=offset, method=method, status_code=status_code)


@router.get("/{log_id}", response_model=RequestLogRead, responses=NOT_FOUND_RESPONSE)
async def get_request_log(
    log_id: str,
    service: RequestLogService = Depends(get_request_log_service),
) -> RequestLogRead:
    return service.get_log(log_id)
