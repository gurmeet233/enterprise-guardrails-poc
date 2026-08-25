"""
`RequestLogService` — persistence for per-request access records.

`create_log` is called from `LoggingMiddleware` for every request; the
router only exposes read paths (`list_logs`/`get_log`) since a request log
entry is system-generated, never client-submitted.
"""

import uuid
from datetime import UTC, datetime

from backend.models.orm import RequestLog
from backend.repositories.request_log_repository import RequestLogRepository
from backend.schemas.request_log import RequestLogCreate, RequestLogRead
from backend.utils.exceptions import ResourceNotFoundError


class RequestLogService:
    def __init__(self, repository: RequestLogRepository) -> None:
        self._repository = repository

    def list_logs(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        method: str | None = None,
        status_code: int | None = None,
    ) -> list[RequestLogRead]:
        rows = self._repository.list(limit=limit, offset=offset, method=method, status_code=status_code)
        return [RequestLogRead.model_validate(row) for row in rows]

    def get_log(self, log_id: str) -> RequestLogRead:
        row = self._repository.get(log_id)
        if row is None:
            raise ResourceNotFoundError(f"RequestLog '{log_id}' not found")
        return RequestLogRead.model_validate(row)

    def create_log(self, payload: RequestLogCreate) -> RequestLogRead:
        row = RequestLog(
            id=str(uuid.uuid4()),
            request_id=payload.request_id,
            method=payload.method,
            path=payload.path,
            status_code=payload.status_code,
            duration_ms=payload.duration_ms,
            user_id=payload.user_id,
            created_at=datetime.now(UTC),
        )
        return RequestLogRead.model_validate(self._repository.create(row))
