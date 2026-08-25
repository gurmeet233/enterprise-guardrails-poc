"""
Request/response schemas for the `/audit-logs` endpoints.

`details` is a plain `dict` at the API boundary; the service layer is
responsible for (de)serializing it to `AuditLog.details_json` since the
ORM column is schema-only storage, not a place for transformation logic.
"""

from datetime import datetime

from pydantic import BaseModel


class AuditLogCreate(BaseModel):
    request_id: str | None = None
    actor: str = "-"
    action: str
    entity_type: str
    entity_id: str | None = None
    details: dict = {}


class AuditLogRead(BaseModel):
    id: str
    request_id: str | None
    actor: str
    action: str
    entity_type: str
    entity_id: str | None
    details: dict
    created_at: datetime
