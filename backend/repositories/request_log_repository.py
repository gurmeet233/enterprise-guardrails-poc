"""Repository for `RequestLog` rows."""

from backend.models.orm import RequestLog
from backend.repositories.base import BaseRepository


class RequestLogRepository(BaseRepository[RequestLog]):
    model = RequestLog
