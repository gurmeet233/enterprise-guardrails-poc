import type {
  GuardrailAuditLogRead,
  PolicyPackRead,
  RiskAssessmentRead,
} from "@/types/audit";
import type { HealthStatus } from "@/types/api";
import type { ChatRequest, ChatResponse } from "@/types/chat";
import { isErrorEnvelope, type ErrorEnvelope } from "@/types/errors";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

/**
 * Thrown by `request()` on a non-2xx response. Carries the parsed
 * `ErrorEnvelope` (backend/middleware/error_handler.py's JSON shape) when
 * the backend returned one, so callers — notably the pipeline
 * visualization, which maps `envelope.error.code` to "which stage
 * blocked" — don't need to re-parse the response body themselves.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly envelope: ErrorEnvelope | null;

  constructor(
    status: number,
    envelope: ErrorEnvelope | null,
    fallbackMessage: string,
  ) {
    super(envelope?.error.message ?? fallbackMessage);
    this.name = "ApiError";
    this.status = status;
    this.envelope = envelope;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const envelope = isErrorEnvelope(body) ? body : null;
    throw new ApiError(
      response.status,
      envelope,
      `Request to ${path} failed with status ${response.status}`,
    );
  }
  return response.json() as Promise<T>;
}

export function getHealth(): Promise<HealthStatus> {
  return request<HealthStatus>("/health");
}

export function postChat(payload: ChatRequest): Promise<ChatResponse> {
  return request<ChatResponse>("/chat", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export interface ListParams {
  limit?: number;
  offset?: number;
}

function toQuery(params: ListParams): string {
  const query = new URLSearchParams();
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  if (params.offset !== undefined) query.set("offset", String(params.offset));
  const serialized = query.toString();
  return serialized ? `?${serialized}` : "";
}

export function getGuardrailAuditLogs(
  params: ListParams = {},
): Promise<GuardrailAuditLogRead[]> {
  return request<GuardrailAuditLogRead[]>(
    `/guardrail-audit-logs${toQuery(params)}`,
  );
}

export function getRiskAssessments(
  params: ListParams = {},
): Promise<RiskAssessmentRead[]> {
  return request<RiskAssessmentRead[]>(`/risk-assessments${toQuery(params)}`);
}

export function getPolicyPacks(
  params: ListParams = {},
): Promise<PolicyPackRead[]> {
  return request<PolicyPackRead[]>(`/policy-packs${toQuery(params)}`);
}
