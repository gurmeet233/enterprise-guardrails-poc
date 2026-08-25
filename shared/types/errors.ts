// Mirrors backend/utils/exceptions.py's `error_code` values. Keep in sync
// manually until OpenAPI-driven codegen replaces this file.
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
  | "POLICY_DENIED"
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
