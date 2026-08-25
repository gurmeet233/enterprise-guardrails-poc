"""
Access logging middleware.

Logs one structured line per request/response with method, path, status
code, and duration, and persists the same data as a `RequestLog` row so
it stays queryable after the process's stdout is gone. Kept separate from
`RequestContextMiddleware` so each middleware has a single responsibility.
"""

import time

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from backend.config.database import get_session_factory
from backend.config.logging_config import get_logger
from backend.observability.metrics import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_IN_PROGRESS,
    HTTP_REQUESTS_TOTAL,
)
from backend.repositories.request_log_repository import RequestLogRepository
from backend.schemas.request_log import RequestLogCreate
from backend.services.request_log_service import RequestLogService
from backend.utils.context import get_request_id, get_user_id

logger = get_logger(__name__)


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Not yet resolved to the matched route at this point — `route_path`
        # is filled in from `request.scope["route"]` after `call_next`
        # returns, so it's read once below and reused for both the metric
        # labels and the in-progress gauge's matching `.dec()`.
        method = request.method
        start_time = time.perf_counter()
        HTTP_REQUESTS_IN_PROGRESS.labels(method=method).inc()
        try:
            response = await call_next(request)
        finally:
            HTTP_REQUESTS_IN_PROGRESS.labels(method=method).dec()
        duration_seconds = time.perf_counter() - start_time
        duration_ms = round(duration_seconds * 1000, 2)

        route = request.scope.get("route")
        route_path = route.path if route is not None else request.url.path
        HTTP_REQUESTS_TOTAL.labels(method=method, route=route_path, status_code=response.status_code).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(method=method, route=route_path).observe(duration_seconds)

        log = logger.info
        if response.status_code >= 500:
            log = logger.error
        elif response.status_code >= 400:
            log = logger.warning
        log(
            "request_completed",
            extra={
                "method": method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        self._persist_request_log(request, response, duration_ms)
        return response

    @staticmethod
    def _persist_request_log(request: Request, response: Response, duration_ms: float) -> None:
        # Best-effort: a persistence hiccup must never fail the actual response.
        session = get_session_factory()()
        try:
            service = RequestLogService(RequestLogRepository(session))
            service.create_log(
                RequestLogCreate(
                    request_id=get_request_id(),
                    method=request.method,
                    path=request.url.path,
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                    user_id=get_user_id(),
                )
            )
        except Exception:
            logger.warning("request_log_persist_failed", exc_info=True)
        finally:
            session.close()
