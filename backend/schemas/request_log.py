"""Request/response schemas for the `/request-logs` endpoints.

`RequestLog` rows have no JSON blob columns, so `RequestLogRead` maps
straight from the ORM object via `from_attributes`.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RequestLogCreate(BaseModel):
    request_id: str
    method: str
    path: str
    status_code: int
    duration_ms: float
    user_id: str | None = None


class RequestLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    request_id: str
    method: str
    path: str
    status_code: int
    duration_ms: float
    user_id: str | None
    created_at: datetime
