"""
Global exception handling.

Registered once on the FastAPI app (see `backend.main`). Translates the
internal `EAGGError` hierarchy — and anything unexpected — into a
consistent JSON error envelope so API consumers never see a raw traceback.
"""

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError as FastAPIRequestValidationError
from fastapi.responses import JSONResponse

from backend.config.logging_config import get_logger
from backend.utils.context import get_request_id
from backend.utils.exceptions import (
    EAGGError,
    InputGuardrailProviderError,
    LLMProviderError,
    OutputGuardrailProviderError,
    PIIDetectionError,
    PolicyEngineProviderError,
)

logger = get_logger(__name__)

# These five (each already covering its own `*TimeoutError` subclass) mean
# an upstream dependency broke — OpenAI, the Prompt Guard/Llama Guard
# endpoint, the PII detector, or OPA. Distinct from `InputGuardrailViolation`/
# `OutputGuardrailViolation`/`PolicyDenialError`, which are expected business
# verdicts, not bugs — those stay at WARNING with no stack trace.
_INFRA_FAILURE_ERRORS = (
    LLMProviderError,
    InputGuardrailProviderError,
    OutputGuardrailProviderError,
    PIIDetectionError,
    PolicyEngineProviderError,
)


def _error_envelope(error_code: str, message: str, details: dict | None = None) -> dict:
    return {
        "error": {
            "code": error_code,
            "message": message,
            "details": details or {},
            "request_id": get_request_id(),
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(EAGGError)
    async def handle_eagg_error(request: Request, exc: EAGGError) -> JSONResponse:
        log_extra = {"error_code": exc.error_code, "path": request.url.path}
        if isinstance(exc, _INFRA_FAILURE_ERRORS):
            logger.error("handled_error", extra=log_extra, exc_info=True)
        else:
            logger.warning("handled_error", extra=log_extra)
        return JSONResponse(
            status_code=exc.http_status,
            content=_error_envelope(exc.error_code, exc.message, exc.details),
        )

    @app.exception_handler(NotImplementedError)
    async def handle_not_implemented_error(request: Request, exc: NotImplementedError) -> JSONResponse:
        # Raised directly by placeholder adapters in this architecture phase.
        # Surfaced as a clean 501 instead of falling through to the generic
        # 500 handler, so scaffold callers get an honest, structured signal.
        logger.info("not_implemented", extra={"path": request.url.path, "detail": str(exc)})
        return JSONResponse(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            content=_error_envelope("ADAPTER_NOT_IMPLEMENTED", str(exc) or "Not implemented yet."),
        )

    @app.exception_handler(FastAPIRequestValidationError)
    async def handle_request_validation_error(
        request: Request, exc: FastAPIRequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=_error_envelope(
                "REQUEST_VALIDATION_ERROR", "Invalid request payload", {"errors": exc.errors()}
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", extra={"path": request.url.path})
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_envelope("INTERNAL_SERVER_ERROR", "An unexpected error occurred."),
        )
