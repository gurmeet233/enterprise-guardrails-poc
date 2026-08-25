import type { RiskLevel, Verdict } from "@/types/common";

/** Semantic tone used to color badges/pills/nodes consistently across the dashboard. */
export type Tone = "success" | "warning" | "danger" | "neutral";

const VERDICT_TONE: Record<Verdict, Tone> = {
  allow: "success",
  log_only: "success",
  flag: "warning",
  redact: "warning",
  escalate: "warning",
  block: "danger",
};

const RISK_LEVEL_TONE: Record<RiskLevel, Tone> = {
  none: "success",
  low: "success",
  medium: "warning",
  high: "warning",
  critical: "danger",
};

export function toneForVerdict(verdict: Verdict): Tone {
  return VERDICT_TONE[verdict];
}

export function toneForRiskLevel(riskLevel: RiskLevel): Tone {
  return RISK_LEVEL_TONE[riskLevel];
}

export function toneClasses(tone: Tone): string {
  switch (tone) {
    case "success":
      return "bg-success/10 text-success border-success/20";
    case "warning":
      return "bg-warning/10 text-warning border-warning/20";
    case "danger":
      return "bg-destructive/10 text-destructive border-destructive/20";
    case "neutral":
      return "bg-muted text-muted-foreground border-border";
  }
}

export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function formatTimestamp(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function formatVerdictLabel(verdict: Verdict): string {
  return verdict.replace("_", " ").replace(/^./, (c) => c.toUpperCase());
}

export function formatCategoryLabel(category: string): string {
  return category
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

export function truncateId(id: string, length = 8): string {
  return id.slice(0, length);
}
