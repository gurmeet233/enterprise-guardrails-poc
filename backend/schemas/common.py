"""Shared API-layer schemas: envelopes reused across multiple endpoints."""

from pydantic import BaseModel


class HealthStatus(BaseModel):
    status: str
    app_name: str
    app_env: str
    api_version: str


class ReadinessCheck(BaseModel):
    name: str
    status: str  # "ok" | "error"
    detail: str | None = None


class ReadinessStatus(BaseModel):
    status: str  # "ready" | "not_ready"
    checks: list[ReadinessCheck]


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict = {}
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


# Shared `responses=` value for any single-resource endpoint that can raise
# `ResourceNotFoundError` (404) — so that outcome shows up in the generated
# OpenAPI/Swagger docs instead of only ever documenting the 200 case.
NOT_FOUND_RESPONSE: dict[int | str, dict] = {
    404: {"model": ErrorResponse, "description": "Resource not found"}
}
