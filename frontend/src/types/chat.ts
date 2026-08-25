// Mirrors backend/schemas/chat.py and the domain models it composes
// (backend/models/guardrail.py, policy.py, pii.py).
import type { RiskLevel, Verdict } from "@/types/common";

export interface ChatMessageIn {
  role: string;
  content: string;
}

export interface ChatRequest {
  conversation_id?: string | null;
  messages: ChatMessageIn[];
  model?: string | null;
  category?: string | null;
}

export interface GuardrailFinding {
  category: string;
  risk_level: RiskLevel;
  description: string;
  confidence: number;
}

export interface GuardrailResult {
  verdict: Verdict;
  guardrail_name: string;
  findings: GuardrailFinding[];
  latency_ms: number | null;
  risk_score: number | null;
}

export interface PolicyRuleMatch {
  rule_id: string;
  description: string;
}

export interface PolicyDecision {
  verdict: Verdict;
  matched_rules: PolicyRuleMatch[];
  reason: string | null;
  latency_ms: number | null;
}

export interface PIIEntity {
  entity_type: string;
  text: string;
  start_offset: number;
  end_offset: number;
  confidence: number;
  risk_level: RiskLevel;
}

export interface PIIDetectionResult {
  entities: PIIEntity[];
  contains_pii: boolean;
  latency_ms: number | null;
}

export interface ChatTrace {
  input_guardrail: GuardrailResult | null;
  policy_decision: PolicyDecision | null;
  pii_detection: PIIDetectionResult | null;
  output_guardrail: GuardrailResult | null;
  // The LLM stage has no `*Result` object of its own in this trace, so its
  // latency lives here rather than nested.
  llm_latency_ms: number | null;
}

// Attached to an error envelope's `details.partial_trace` when a later
// stage fails (backend/guardrails/pipeline.py) — whatever earlier stages
// completed before the failure, so their results aren't lost just because
// the overall request errored. `null` for a given key means that stage
// was skipped (disabled), not that it failed.
export interface PartialTrace {
  input_guardrail: GuardrailResult | null;
  pii_detection: PIIDetectionResult | null;
  policy_decision: PolicyDecision | null;
}

export interface ChatResponse {
  conversation_id: string;
  request_id: string;
  reply: string;
  model: string;
  risk_score: number;
  risk_level: RiskLevel;
  latency_ms: number;
  trace: ChatTrace;
}
