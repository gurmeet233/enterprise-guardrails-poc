"""
`GuardrailAuditLogQueryService` — read-only access to `GuardrailAuditLogRecord`
rows for the `/guardrail-audit-logs` endpoint.

Named distinctly from `GuardrailAuditLogRepository` (which every stage
service already uses directly to *write* its own decision) to make clear
this is a separate, read-only capability for browsing the audit trail —
not a dependency the write path needs to go through.
"""

import json

from backend.models.orm import GuardrailAuditLogRecord
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.schemas.guardrail_audit_log import GuardrailAuditLogRead
from backend.utils.exceptions import ResourceNotFoundError


class GuardrailAuditLogQueryService:
    def __init__(self, repository: GuardrailAuditLogRepository) -> None:
        self._repository = repository

    def list_logs(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        stage: str | None = None,
        verdict: str | None = None,
        provider_name: str | None = None,
    ) -> list[GuardrailAuditLogRead]:
        rows = self._repository.list(
            limit=limit, offset=offset, stage=stage, verdict=verdict, provider_name=provider_name
        )
        return [self._to_schema(row) for row in rows]

    def get_log(self, log_id: str) -> GuardrailAuditLogRead:
        row = self._repository.get(log_id)
        if row is None:
            raise ResourceNotFoundError(f"GuardrailAuditLogRecord '{log_id}' not found")
        return self._to_schema(row)

    @staticmethod
    def _to_schema(row: GuardrailAuditLogRecord) -> GuardrailAuditLogRead:
        return GuardrailAuditLogRead(
            id=row.id,
            request_id=row.request_id,
            stage=row.stage,
            provider_name=row.provider_name,
            verdict=row.verdict,
            details=json.loads(row.details_json),
            created_at=row.created_at,
        )
