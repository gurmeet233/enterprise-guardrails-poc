// Mirrors backend/models/common.py::Verdict.
export const VERDICTS = ["allow", "block", "flag", "redact", "escalate", "log_only"] as const;
export type Verdict = (typeof VERDICTS)[number];

// Mirrors backend/models/common.py::RiskLevel.
export const RISK_LEVELS = ["none", "low", "medium", "high", "critical"] as const;
export type RiskLevel = (typeof RISK_LEVELS)[number];
