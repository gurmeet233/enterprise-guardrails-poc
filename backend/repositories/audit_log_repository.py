"""Repository for `AuditLog` rows."""

from backend.models.orm import AuditLog
from backend.repositories.base import BaseRepository


class AuditLogRepository(BaseRepository[AuditLog]):
    model = AuditLog
