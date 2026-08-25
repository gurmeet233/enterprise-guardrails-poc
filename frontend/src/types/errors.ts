// Mirrors backend/utils/exceptions.py's `error_code` values and the global
// exception handler's JSON envelope (backend/middleware/error_handler.py).
// Duplicated from shared/types/errors.ts per the src/types-first convention.
export type ErrorCode =
  | "CONFIGURATION_ERROR"
  | "ADAPTER_NOT_CONFIGURED"
  | "ADAPTER_NOT_IMPLEMENTED"
  | "LLM_PROVIDER_ERROR"
  | "LLM_TIMEOUT"
  | "INPUT_GUARDRAIL_VIOLATION"
  | "INPUT_GUARDRAIL_PROVIDER_ERROR"
  | "INPUT_GUARDRAIL_TIMEOUT"
  | "OUTPUT_GUARDRAIL_VIOLATION"
  | "OUTPUT_GUARDRAIL_PROVIDER_ERROR"
  | "OUTPUT_GUARDRAIL_TIMEOUT"
  | "POLICY_DENIED"
  | "POLICY_ESCALATION_REQUIRED"
  | "POLICY_ENGINE_PROVIDER_ERROR"
  | "POLICY_ENGINE_TIMEOUT"
  | "PII_DETECTION_ERROR"
  | "PII_DETECTION_TIMEOUT"
  | "VALIDATION_EXECUTION_ERROR"
  | "REQUEST_VALIDATION_ERROR"
  | "RESOURCE_NOT_FOUND"
  | "INTERNAL_SERVER_ERROR";

export interface ErrorEnvelope {
  error: {
    code: ErrorCode;
    message: string;
    details: Record<string, unknown>;
    request_id: string;
  };
}

/** Type guard for the shape `client.ts` throws on a non-2xx `/chat` response. */
export function isErrorEnvelope(value: unknown): value is ErrorEnvelope {
  return (
    typeof value === "object" &&
    value !== null &&
    "error" in value &&
    typeof (value as ErrorEnvelope).error?.code === "string"
  );
}
