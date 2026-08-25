// Mirrors backend/schemas/guardrail_audit_log.py, risk_assessment.py, policy_pack.py.
import type { RiskLevel, Verdict } from "@/types/common";

// One row per pipeline stage per request (stage=input|pii|policy|llm|output)
// — the real "audit every evaluation" trail, distinct from the generic
// who-did-what AuditLog table (backend/schemas/audit_log.py), which nothing
// in the chat pipeline writes to.
export interface GuardrailAuditLogRead {
  id: string;
  request_id: string;
  stage: string;
  provider_name: string;
  verdict: Verdict;
  details: Record<string, unknown>;
  created_at: string;
}

export interface RiskAssessmentRead {
  id: string;
  request_id: string;
  conversation_id: string | null;
  risk_level: RiskLevel;
  risk_score: number;
  category: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface PolicyPackRead {
  id: string;
  name: string;
  version: string;
  description: string | null;
  category: string;
  is_active: boolean;
  rules: unknown[];
  rego_source: string;
  created_at: string;
  updated_at: string;
}
