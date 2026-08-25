"""
`AuditLogService` — CRUD orchestration for `AuditLog` entries.

Pure persistence, no AI/guardrail logic: parses/serializes the JSON
`details` blob and translates a missing row into `ResourceNotFoundError`
so routers never touch SQLAlchemy or raw dict shapes. No update/delete —
audit entries are append-only by design.
"""

import json
import uuid
from datetime import UTC, datetime

from backend.models.orm import AuditLog
from backend.repositories.audit_log_repository import AuditLogRepository
from backend.schemas.audit_log import AuditLogCreate, AuditLogRead
from backend.utils.exceptions import ResourceNotFoundError


class AuditLogService:
    def __init__(self, repository: AuditLogRepository) -> None:
        self._repository = repository

    def list_logs(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        actor: str | None = None,
        action: str | None = None,
        entity_type: str | None = None,
    ) -> list[AuditLogRead]:
        rows = self._repository.list(
            limit=limit, offset=offset, actor=actor, action=action, entity_type=entity_type
        )
        return [self._to_schema(row) for row in rows]

    def get_log(self, log_id: str) -> AuditLogRead:
        row = self._repository.get(log_id)
        if row is None:
            raise ResourceNotFoundError(f"AuditLog '{log_id}' not found")
        return self._to_schema(row)

    def create_log(self, payload: AuditLogCreate) -> AuditLogRead:
        row = AuditLog(
            id=str(uuid.uuid4()),
            request_id=payload.request_id,
            actor=payload.actor,
            action=payload.action,
            entity_type=payload.entity_type,
            entity_id=payload.entity_id,
            details_json=json.dumps(payload.details),
            created_at=datetime.now(UTC),
        )
        return self._to_schema(self._repository.create(row))

    @staticmethod
    def _to_schema(row: AuditLog) -> AuditLogRead:
        return AuditLogRead(
            id=row.id,
            request_id=row.request_id,
            actor=row.actor,
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            details=json.loads(row.details_json),
            created_at=row.created_at,
        )
