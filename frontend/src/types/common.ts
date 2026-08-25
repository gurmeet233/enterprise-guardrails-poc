// Mirrors backend/models/common.py::Verdict and ::RiskLevel. Duplicated
// here per the documented convention (src/types/ first, migrate to
// shared/types/ once duplicated on both sides) — see shared/constants/verdicts.ts.
export const VERDICTS = [
  "allow",
  "block",
  "flag",
  "redact",
  "escalate",
  "log_only",
] as const;
export type Verdict = (typeof VERDICTS)[number];

export const RISK_LEVELS = [
  "none",
  "low",
  "medium",
  "high",
  "critical",
] as const;
export type RiskLevel = (typeof RISK_LEVELS)[number];

export const INDUSTRIES = [
  "healthcare",
  "hr",
  "financial",
  "enterprise",
] as const;
export type Industry = (typeof INDUSTRIES)[number];
