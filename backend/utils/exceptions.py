"""
Application-wide exception hierarchy.

All custom exceptions inherit from `EAGGError` so the global exception
handler (`backend.middleware.error_handler`) can catch a single base type
and map subclasses to the correct HTTP status + error code. Business logic
should raise these instead of bare `Exception` / `HTTPException`.
"""

from __future__ import annotations


class EAGGError(Exception):
    """Base class for all application-raised errors."""

    error_code: str = "EAGG_ERROR"
    http_status: int = 500

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


# --- Configuration ---
class ConfigurationError(EAGGError):
    error_code = "CONFIGURATION_ERROR"
    http_status = 500


# --- Adapter / provider wiring ---
class AdapterNotConfiguredError(EAGGError):
    """Raised when a requested provider has no registered adapter."""

    error_code = "ADAPTER_NOT_CONFIGURED"
    http_status = 501


class AdapterNotImplementedError(EAGGError):
    """Raised by placeholder adapters until a real implementation lands."""

    error_code = "ADAPTER_NOT_IMPLEMENTED"
    http_status = 501


# --- LLM ---
class LLMProviderError(EAGGError):
    error_code = "LLM_PROVIDER_ERROR"
    http_status = 502


class LLMTimeoutError(LLMProviderError):
    error_code = "LLM_TIMEOUT"
    http_status = 504


# --- Guardrails ---
class InputGuardrailViolation(EAGGError):
    error_code = "INPUT_GUARDRAIL_VIOLATION"
    http_status = 400


class InputGuardrailProviderError(EAGGError):
    """Raised when the input guardrail model/service itself cannot be reached
    or returns an unusable response — distinct from `InputGuardrailViolation`,
    which means the guardrail responded and blocked the prompt."""

    error_code = "INPUT_GUARDRAIL_PROVIDER_ERROR"
    http_status = 502


class InputGuardrailTimeoutError(InputGuardrailProviderError):
    error_code = "INPUT_GUARDRAIL_TIMEOUT"
    http_status = 504


class OutputGuardrailViolation(EAGGError):
    error_code = "OUTPUT_GUARDRAIL_VIOLATION"
    http_status = 502


class OutputGuardrailProviderError(EAGGError):
    """Raised when the output guardrail model/service itself cannot be reached
    or returns an unusable response — distinct from `OutputGuardrailViolation`,
    which means the guardrail responded and blocked the response."""

    error_code = "OUTPUT_GUARDRAIL_PROVIDER_ERROR"
    http_status = 502


class OutputGuardrailTimeoutError(OutputGuardrailProviderError):
    error_code = "OUTPUT_GUARDRAIL_TIMEOUT"
    http_status = 504


# --- Policy ---
class PolicyDenialError(EAGGError):
    error_code = "POLICY_DENIED"
    http_status = 403


class PolicyEscalationError(EAGGError):
    """Raised on `Verdict.ESCALATE` — the action needs human sign-off before
    it can proceed, distinct from `PolicyDenialError` (flatly refused) only
    via `error_code`, not `http_status`: both mean "this chat request did
    not complete and there is no `reply`", the same as any other blocked
    request, so both share `PolicyDenialError`'s 403.

    This used to be `202 Accepted` ("the request was understood and
    recorded, just not completed automatically") — a real bug, not just a
    style choice: 202 is in the 2xx range, and the response body is still
    the same `{"error": {...}}` envelope every `EAGGError` produces, not a
    `ChatResponse`. Every standard HTTP client (`fetch`'s `response.ok`,
    axios's default `validateStatus`, ...) treats any 2xx as success by
    default, so a generic client — this project's own dashboard included,
    confirmed live: selecting an escalate sample rendered a blank white
    page — would try to parse an error envelope as a success payload and
    crash reading fields (`.trace`, `.risk_score`, ...) that don't exist on
    it. A 2xx paired with an error-shaped body isn't valid for any HTTP
    client to handle correctly, not just this one.
    """

    error_code = "POLICY_ESCALATION_REQUIRED"
    http_status = 403


class PolicyEngineProviderError(EAGGError):
    """Raised when the policy engine (e.g. OPA) itself cannot be reached, returns
    an unusable response, or fails to load a policy — distinct from
    `PolicyDenialError`, which means the engine responded and denied the request."""

    error_code = "POLICY_ENGINE_PROVIDER_ERROR"
    http_status = 502


class PolicyEngineTimeoutError(PolicyEngineProviderError):
    error_code = "POLICY_ENGINE_TIMEOUT"
    http_status = 504


# --- PII ---
class PIIDetectionError(EAGGError):
    error_code = "PII_DETECTION_ERROR"
    http_status = 502


class PIIDetectionTimeoutError(PIIDetectionError):
    error_code = "PII_DETECTION_TIMEOUT"
    http_status = 504


# --- Validation ---
class ValidationExecutionError(EAGGError):
    error_code = "VALIDATION_EXECUTION_ERROR"
    http_status = 502


# --- Request validation (input to the API itself) ---
class RequestValidationError(EAGGError):
    error_code = "REQUEST_VALIDATION_ERROR"
    http_status = 422


# --- Not found ---
class ResourceNotFoundError(EAGGError):
    error_code = "RESOURCE_NOT_FOUND"
    http_status = 404
