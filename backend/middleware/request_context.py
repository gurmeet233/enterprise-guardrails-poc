"""
Assigns a unique request ID (and, once auth exists, a user ID) to every
inbound request and exposes it via `ContextVar`s so logging and error
responses can correlate to a single request without explicit threading.
"""

import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from backend.utils.context import request_id_var, user_id_var

REQUEST_ID_HEADER = "X-Request-ID"


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER, str(uuid.uuid4()))
        request_id_token = request_id_var.set(request_id)
        user_id_token = user_id_var.set("-")  # populated post-authentication in a later phase

        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(request_id_token)
            user_id_var.reset(user_id_token)

        response.headers[REQUEST_ID_HEADER] = request_id
        return response
