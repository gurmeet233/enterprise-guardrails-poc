"""Repository for `GuardrailAuditLogRecord` rows."""

from backend.models.orm import GuardrailAuditLogRecord
from backend.repositories.base import BaseRepository


class GuardrailAuditLogRepository(BaseRepository[GuardrailAuditLogRecord]):
    model = GuardrailAuditLogRecord
