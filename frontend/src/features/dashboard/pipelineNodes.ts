import type { ApiError } from "@/api/client";
import type {
  ChatResponse,
  GuardrailResult,
  PIIDetectionResult,
  PartialTrace,
  PolicyDecision,
} from "@/types/chat";
import type { ErrorCode } from "@/types/errors";

export type PipelineNodeKey =
  "input" | "pii" | "policy" | "llm" | "output" | "response";

export type PipelineNodeState =
  | "idle" // nothing submitted yet
  | "pending" // request in flight, stage not yet resolved
  | "passed" // stage ran, allowed through cleanly
  | "flagged" // stage ran, allowed through but recorded a concern
  | "blocked" // stage ran and stopped the request
  | "escalated" // stage ran and the request needs human sign-off (distinct
  // from "blocked" — same as the success-path `Verdict.ESCALATE`, which
  // already gets its own warning/orange tone via `toneForVerdict`; this is
  // the error-envelope-path equivalent, for when escalation raises before
  // `trace.policy_decision` exists)
  | "unavailable" // stage's adapter errored/timed out (infra, not a content decision)
  | "skipped" // stage disabled in this deployment
  | "not-reached"; // pipeline stopped at an earlier stage

export interface PipelineNode {
  key: PipelineNodeKey;
  label: string;
  state: PipelineNodeState;
  detail: string | null;
  latencyMs: number | null;
}

export const PIPELINE_NODE_LABELS: Record<PipelineNodeKey, string> = {
  input: "Input Guardrails",
  pii: "PII Detection",
  policy: "OPA Policy",
  llm: "LLM",
  output: "Output Guardrails",
  response: "Response",
};

const NODE_ORDER: PipelineNodeKey[] = [
  "input",
  "pii",
  "policy",
  "llm",
  "output",
  "response",
];

// Maps a backend error_code to which stage produced it, and whether that
// stage made a content decision ("blocked"/"escalated") or the adapter
// itself failed ("unavailable") — see backend/utils/exceptions.py for the
// same split (e.g. InputGuardrailViolation vs InputGuardrailProviderError).
const ERROR_CODE_STAGE: Partial<
  Record<ErrorCode, { key: PipelineNodeKey; state: "blocked" | "escalated" | "unavailable" }>
> = {
  INPUT_GUARDRAIL_VIOLATION: { key: "input", state: "blocked" },
  INPUT_GUARDRAIL_PROVIDER_ERROR: { key: "input", state: "unavailable" },
  INPUT_GUARDRAIL_TIMEOUT: { key: "input", state: "unavailable" },
  PII_DETECTION_ERROR: { key: "pii", state: "unavailable" },
  PII_DETECTION_TIMEOUT: { key: "pii", state: "unavailable" },
  POLICY_DENIED: { key: "policy", state: "blocked" },
  POLICY_ESCALATION_REQUIRED: { key: "policy", state: "escalated" },
  POLICY_ENGINE_PROVIDER_ERROR: { key: "policy", state: "unavailable" },
  POLICY_ENGINE_TIMEOUT: { key: "policy", state: "unavailable" },
  LLM_PROVIDER_ERROR: { key: "llm", state: "unavailable" },
  LLM_TIMEOUT: { key: "llm", state: "unavailable" },
  OUTPUT_GUARDRAIL_VIOLATION: { key: "output", state: "blocked" },
  OUTPUT_GUARDRAIL_PROVIDER_ERROR: { key: "output", state: "unavailable" },
  OUTPUT_GUARDRAIL_TIMEOUT: { key: "output", state: "unavailable" },
};

function node(
  key: PipelineNodeKey,
  state: PipelineNodeState,
  detail: string | null,
  latencyMs: number | null = null,
): PipelineNode {
  return { key, label: PIPELINE_NODE_LABELS[key], state, detail, latencyMs };
}

function guardrailNode(
  key: "input" | "output",
  result: GuardrailResult | null,
): PipelineNode {
  if (!result) return node(key, "skipped", "Not configured");
  const state: PipelineNodeState =
    result.verdict === "allow" || result.verdict === "log_only"
      ? "passed"
      : "flagged";
  const detail =
    result.findings.length > 0
      ? result.findings.map((f) => f.category).join(", ")
      : "No findings";
  return node(key, state, detail, result.latency_ms);
}

function piiNode(result: PIIDetectionResult | null): PipelineNode {
  if (!result) return node("pii", "skipped", "Not configured");
  const count = result.entities.length;
  const detail =
    count > 0
      ? `${count} entit${count === 1 ? "y" : "ies"} masked`
      : "No PII detected";
  return node("pii", result.contains_pii ? "flagged" : "passed", detail);
}

function policyNode(decision: PolicyDecision | null): PipelineNode {
  if (!decision) return node("policy", "skipped", "Not configured");
  const state: PipelineNodeState =
    decision.verdict === "allow" || decision.verdict === "log_only"
      ? "passed"
      : "flagged";
  return node("policy", state, decision.reason);
}

function idleNodes(): PipelineNode[] {
  return NODE_ORDER.map((key) => node(key, "idle", null));
}

function pendingNodes(): PipelineNode[] {
  return NODE_ORDER.map((key) => node(key, "pending", null));
}

function nodesFromResponse(response: ChatResponse): PipelineNode[] {
  const { trace } = response;
  return [
    guardrailNode("input", trace.input_guardrail),
    piiNode(trace.pii_detection),
    policyNode(trace.policy_decision),
    node("llm", "passed", response.model),
    guardrailNode("output", trace.output_guardrail),
    node("response", "passed", `${response.reply.length} characters`),
  ];
}

// Renders whatever stages completed before the failure using the same
// per-stage logic as a successful response — `partial_trace` (attached by
// backend/guardrails/pipeline.py to the error's `details`) carries their
// real results, not just a generic "passed".
function nodeFromPartialTrace(
  key: PipelineNodeKey,
  partialTrace: PartialTrace | undefined,
): PipelineNode {
  if (!partialTrace) return node(key, "passed", null);
  switch (key) {
    case "input":
      return guardrailNode("input", partialTrace.input_guardrail);
    case "pii":
      return piiNode(partialTrace.pii_detection);
    case "policy":
      return policyNode(partialTrace.policy_decision);
    default:
      return node(key, "passed", null);
  }
}

// Whatever stages completed before a later one failed — see
// backend/guardrails/pipeline.py and types/chat.ts::PartialTrace. Shared by
// the pipeline visualization, the right panel, and the explainability
// panel, so all three agree on how a blocked/failed request is read back.
export function partialTraceFrom(
  error: ApiError | undefined,
): PartialTrace | undefined {
  return error?.envelope?.error.details.partial_trace as
    PartialTrace | undefined;
}

// Which stage produced the error, and whether it was a content decision
// ("blocked"/"escalated") or an infra failure ("unavailable") —
// `undefined` if the error_code isn't one this app maps to a specific stage.
export function blockedStageFrom(
  error: ApiError | undefined,
): { key: PipelineNodeKey; state: "blocked" | "escalated" | "unavailable" } | undefined {
  const code = error?.envelope?.error.code;
  return code ? ERROR_CODE_STAGE[code] : undefined;
}

function nodesFromError(error: ApiError): PipelineNode[] {
  const mapped = blockedStageFrom(error);

  if (!mapped) {
    // An error we can't map to a specific stage (e.g. a 5xx unrelated to
    // any guardrail stage) — show every node as unresolved rather than
    // guessing which one is responsible.
    return NODE_ORDER.map((key) => node(key, "not-reached", null));
  }

  const failedIndex = NODE_ORDER.indexOf(mapped.key);
  const details = error.envelope?.error.details;
  const partialTrace = partialTraceFrom(error);
  const detailText =
    (details && typeof details.reason === "string" && details.reason) ||
    (details && Array.isArray(details.findings) && details.findings.length > 0
      ? details.findings
          .map((f: { category?: string }) => f.category)
          .join(", ")
      : null) ||
    error.message;

  return NODE_ORDER.map((key, index) => {
    if (index < failedIndex) return nodeFromPartialTrace(key, partialTrace);
    if (index === failedIndex) return node(key, mapped.state, detailText);
    return node(key, "not-reached", null);
  });
}

export function buildPipelineNodes(
  status: "idle" | "pending" | "success" | "error",
  response: ChatResponse | undefined,
  error: ApiError | undefined,
): PipelineNode[] {
  if (status === "success" && response) return nodesFromResponse(response);
  if (status === "error" && error) return nodesFromError(error);
  if (status === "pending") return pendingNodes();
  return idleNodes();
}
