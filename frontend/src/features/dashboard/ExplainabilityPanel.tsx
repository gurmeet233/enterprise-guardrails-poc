import { StatusBadge } from "@/components/StatusBadge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  PIPELINE_NODE_LABELS,
  blockedStageFrom,
  partialTraceFrom,
  type PipelineNodeKey,
} from "@/features/dashboard/pipelineNodes";
import { formatLatency, toneForRiskLevel, toneForVerdict } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ApiError } from "@/api/client";
import type {
  ChatResponse,
  GuardrailFinding,
  GuardrailResult,
  PolicyRuleMatch,
} from "@/types/chat";
import type { Verdict } from "@/types/common";

interface ExplainabilityPanelProps {
  status: "idle" | "pending" | "success" | "error";
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}

// Answers, in order: why was the request blocked (if it was), which
// guardrails triggered, which OPA policy fired, each finding's confidence,
// and the latency of every guardrail stage. Reads the same `ChatResponse`/
// `ApiError`/`partial_trace` data as `PipelineVisualization`/`RightPanel`,
// just organized as an explanation rather than a live status view.
export function ExplainabilityPanel({
  status,
  response,
  error,
}: ExplainabilityPanelProps) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-semibold text-foreground">
          Explainability
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <Headline status={status} response={response} error={error} />
        {(response || error) && (
          <>
            <Separator />
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <TriggeredGuardrails response={response} error={error} />
              <OpaPolicy response={response} error={error} />
            </div>
            <Separator />
            <LatencyBreakdown response={response} error={error} />
          </>
        )}
      </CardContent>
    </Card>
  );
}

function SectionTitle({ children }: { children: string }) {
  return (
    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
      {children}
    </h3>
  );
}

function Headline({ status, response, error }: ExplainabilityPanelProps) {
  if (status === "idle") {
    return (
      <p className="text-sm text-muted-foreground">
        Submit a prompt to see why it was allowed or blocked.
      </p>
    );
  }
  if (status === "pending") {
    return <Skeleton className="h-6 w-3/4" />;
  }
  if (error) {
    const mapped = blockedStageFrom(error);
    const stageLabel = mapped ? PIPELINE_NODE_LABELS[mapped.key] : null;
    const verb =
      mapped?.state === "unavailable"
        ? "was unavailable at"
        : mapped?.state === "escalated"
          ? "was escalated by"
          : "was blocked by";
    const headlineColor =
      mapped?.state === "escalated" ? "text-warning" : "text-destructive";
    return (
      <div className="flex flex-col gap-1">
        <p className={cn("text-base font-semibold", headlineColor)}>
          {stageLabel ? `Request ${verb} ${stageLabel}` : "Request failed"}
        </p>
        <p className="text-sm text-muted-foreground">{error.message}</p>
      </div>
    );
  }
  if (response) {
    const findingCount = countFindings(response);
    return (
      <div className="flex flex-col gap-1">
        <p className="text-base font-semibold text-foreground">
          {findingCount === 0
            ? "Request allowed — no guardrails triggered"
            : `Request allowed — ${findingCount} finding${findingCount === 1 ? "" : "s"} recorded`}
        </p>
        <p className="text-sm text-muted-foreground">
          Risk score {response.risk_score.toFixed(2)} ({response.risk_level})
        </p>
      </div>
    );
  }
  return null;
}

function countFindings(response: ChatResponse): number {
  const { input_guardrail, output_guardrail, policy_decision, pii_detection } =
    response.trace;
  return (
    (input_guardrail?.findings.length ?? 0) +
    (output_guardrail?.findings.length ?? 0) +
    (policy_decision && policy_decision.verdict !== "allow" ? 1 : 0) +
    (pii_detection?.contains_pii ? pii_detection.entities.length : 0)
  );
}

function FindingRow({
  stageLabel,
  finding,
}: {
  stageLabel: string;
  finding: GuardrailFinding;
}) {
  return (
    <li className="flex items-start justify-between gap-3 py-1.5">
      <div className="flex flex-col gap-0.5">
        <span className="text-sm font-medium text-foreground">
          {finding.category}
        </span>
        <span className="text-xs text-muted-foreground">
          {stageLabel} — {finding.description}
        </span>
      </div>
      <div className="flex flex-col items-end gap-1">
        <StatusBadge
          label={finding.risk_level}
          tone={toneForRiskLevel(finding.risk_level)}
        />
        <span className="text-xs text-muted-foreground">
          {Math.round(finding.confidence * 100)}% confidence
        </span>
      </div>
    </li>
  );
}

function TriggeredGuardrails({
  response,
  error,
}: {
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}) {
  const input =
    response?.trace.input_guardrail ??
    partialTraceFrom(error)?.input_guardrail ??
    null;
  const output = response?.trace.output_guardrail ?? null;
  const rows: Array<{ stageLabel: string; result: GuardrailResult | null }> = [
    { stageLabel: PIPELINE_NODE_LABELS.input, result: input },
    { stageLabel: PIPELINE_NODE_LABELS.output, result: output },
  ];
  const findings = rows.flatMap(({ stageLabel, result }) =>
    (result?.findings ?? []).map((finding) => ({ stageLabel, finding })),
  );

  return (
    <div className="flex flex-col gap-2">
      <SectionTitle>Triggered guardrails</SectionTitle>
      {findings.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No guardrail findings for this request.
        </p>
      ) : (
        <ul className="flex flex-col divide-y divide-border">
          {findings.map(({ stageLabel, finding }, index) => (
            <FindingRow
              key={`${stageLabel}-${index}`}
              stageLabel={stageLabel}
              finding={finding}
            />
          ))}
        </ul>
      )}
    </div>
  );
}

interface PolicyDecisionLike {
  verdict: Verdict;
  reason: string | null | undefined;
  matched_rules: PolicyRuleMatch[];
}

function PolicyDecisionDetails({ decision }: { decision: PolicyDecisionLike }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <span className="text-sm text-muted-foreground">Decision</span>
        <StatusBadge label={decision.verdict} tone={toneForVerdict(decision.verdict)} />
      </div>
      {decision.reason && (
        <p className="text-sm text-foreground">{decision.reason}</p>
      )}
      {decision.matched_rules.length > 0 ? (
        <ul className="flex flex-col gap-1.5">
          {decision.matched_rules.map((rule) => (
            <li
              key={rule.rule_id}
              className="rounded-md border border-border bg-muted px-3 py-2"
            >
              <div className="font-mono text-xs text-foreground">
                {rule.rule_id}
              </div>
              <div className="text-xs text-muted-foreground">
                {rule.description}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-muted-foreground">
          No rules matched — default decision applied.
        </p>
      )}
    </div>
  );
}

// A block/escalate verdict raises *from inside* `PolicyService.evaluate` —
// before `GuardrailPipeline.run`'s `policy_decision` local ever gets
// assigned — so it never reaches `partial_trace` (`partial_trace` only
// carries stages that completed *before* the one that failed). The real
// decision info (verdict/reason/matched_rules) is exactly what the
// exception's own `details` are, so this fabricates the equivalent
// `PolicyDecisionLike` from the error envelope instead of what used to be
// here: a generic "Policy engine not configured" message shown even
// though the policy engine is exactly what stopped the request.
function policyDecisionFromError(error: ApiError | undefined): PolicyDecisionLike | null {
  const mapped = blockedStageFrom(error);
  if (mapped?.key !== "policy" || (mapped.state !== "blocked" && mapped.state !== "escalated")) {
    return null;
  }
  const details = error?.envelope?.error.details;
  const matchedRules = Array.isArray(details?.matched_rules) ? details.matched_rules : [];
  return {
    verdict: mapped.state === "escalated" ? "escalate" : "block",
    reason: typeof details?.reason === "string" ? details.reason : null,
    matched_rules: matchedRules as PolicyRuleMatch[],
  };
}

function OpaPolicy({
  response,
  error,
}: {
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}) {
  const decision: PolicyDecisionLike | null =
    response?.trace.policy_decision ??
    partialTraceFrom(error)?.policy_decision ??
    policyDecisionFromError(error);

  return (
    <div className="flex flex-col gap-2">
      <SectionTitle>OPA policy</SectionTitle>
      {!decision ? (
        <p className="text-sm text-muted-foreground">
          Policy engine not configured for this request.
        </p>
      ) : (
        <PolicyDecisionDetails decision={decision} />
      )}
    </div>
  );
}

function LatencyBreakdown({
  response,
  error,
}: {
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}) {
  const partial = partialTraceFrom(error);
  const rows: Array<[PipelineNodeKey, number | null]> = response
    ? [
        ["input", response.trace.input_guardrail?.latency_ms ?? null],
        ["pii", response.trace.pii_detection?.latency_ms ?? null],
        ["policy", response.trace.policy_decision?.latency_ms ?? null],
        ["llm", response.trace.llm_latency_ms],
        ["output", response.trace.output_guardrail?.latency_ms ?? null],
      ]
    : [
        ["input", partial?.input_guardrail?.latency_ms ?? null],
        ["pii", partial?.pii_detection?.latency_ms ?? null],
        ["policy", partial?.policy_decision?.latency_ms ?? null],
        ["llm", null],
        ["output", null],
      ];
  const hasAnyLatency = rows.some(([, latency]) => latency !== null);

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <SectionTitle>Latency per guardrail</SectionTitle>
        {response && (
          <span className="text-xs text-muted-foreground">
            Total {formatLatency(response.latency_ms)}
          </span>
        )}
      </div>
      {!hasAnyLatency ? (
        <p className="text-sm text-muted-foreground">
          No stage completed before this request failed.
        </p>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {rows.map(([key, latency]) => (
            <div
              key={key}
              className="rounded-md border border-border bg-card px-3 py-2"
            >
              <div className="text-xs text-muted-foreground">
                {PIPELINE_NODE_LABELS[key]}
              </div>
              <div className="text-sm font-medium text-foreground">
                {formatLatency(latency)}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
