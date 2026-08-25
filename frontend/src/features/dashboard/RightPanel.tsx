import { useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";

import { StatusBadge } from "@/components/StatusBadge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { partialTraceFrom } from "@/features/dashboard/pipelineNodes";
import { usePolicyPacks } from "@/hooks/usePolicyPacks";
import {
  formatCategoryLabel,
  formatLatency,
  toneForRiskLevel,
  toneForVerdict,
  type Tone,
} from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ApiError } from "@/api/client";
import type { ChatResponse, GuardrailResult } from "@/types/chat";
import type { Industry } from "@/types/common";

interface RightPanelProps {
  status: "idle" | "pending" | "success" | "error";
  response: ChatResponse | undefined;
  error: ApiError | undefined;
  industry: Industry;
}

export function RightPanel({
  status,
  response,
  error,
  industry,
}: RightPanelProps) {
  return (
    <div className="flex flex-col gap-4">
      <RiskScoreCard status={status} response={response} />
      <PolicyPackCard industry={industry} response={response} error={error} />
      <DetectedPiiCard status={status} response={response} error={error} />
      <GuardrailDecisionsCard
        status={status}
        response={response}
        error={error}
      />
      <LatencyCard status={status} response={response} />
      <AuditIdCard response={response} error={error} />
    </div>
  );
}

function PanelCard({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {title}
        </CardTitle>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

function EmptyState() {
  return (
    <p className="text-sm text-muted-foreground">
      Submit a prompt to see results.
    </p>
  );
}

// A tone-colored progress bar. Composed from a plain div rather than
// components/ui/progress.tsx, whose generated Indicator hardcodes
// `bg-primary` with no prop to override it — hand-editing that file to add
// one would violate the "shadcn primitives stay as generated" convention.
function ToneBar({ value, tone }: { value: number; tone: Tone }) {
  const barClass = {
    success: "bg-success",
    warning: "bg-warning",
    danger: "bg-destructive",
    neutral: "bg-muted-foreground",
  }[tone];
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-secondary">
      <div
        className={cn("h-full rounded-full transition-all", barClass)}
        style={{ width: `${Math.min(Math.max(value, 0), 100)}%` }}
      />
    </div>
  );
}

function RiskScoreCard({
  status,
  response,
}: {
  status: RightPanelProps["status"];
  response: ChatResponse | undefined;
}) {
  if (status === "pending") {
    return (
      <PanelCard title="Risk Score">
        <Skeleton className="h-8 w-20" />
      </PanelCard>
    );
  }
  if (!response) {
    return (
      <PanelCard title="Risk Score">
        <EmptyState />
      </PanelCard>
    );
  }
  const tone = toneForRiskLevel(response.risk_level);
  return (
    <PanelCard title="Risk Score">
      <div className="flex items-center justify-between">
        <span className="text-3xl font-semibold tracking-tight text-foreground">
          {response.risk_score.toFixed(2)}
        </span>
        <StatusBadge label={response.risk_level} tone={tone} />
      </div>
      <div className="mt-3">
        <ToneBar value={response.risk_score * 100} tone={tone} />
      </div>
    </PanelCard>
  );
}

function PolicyPackCard({
  industry,
  response,
  error,
}: {
  industry: Industry;
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}) {
  const { data: packs, isLoading } = usePolicyPacks();
  const activePack = packs?.find(
    (pack) => pack.category === industry && pack.is_active,
  );
  const decision =
    response?.trace.policy_decision ?? partialTraceFrom(error)?.policy_decision;

  return (
    <PanelCard title="Policy Pack">
      {isLoading ? (
        <Skeleton className="h-5 w-32" />
      ) : activePack ? (
        <div className="flex flex-col gap-1">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-foreground">
              {activePack.name}
            </span>
            <span className="text-xs text-muted-foreground">
              v{activePack.version}
            </span>
          </div>
          <span className="text-xs text-muted-foreground">
            {formatCategoryLabel(activePack.category)}
          </span>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">
          No active pack for {formatCategoryLabel(industry)}
        </p>
      )}
      {decision && (
        <>
          <Separator className="my-3" />
          <div className="flex items-center justify-between">
            <span className="text-xs text-muted-foreground">This request</span>
            <StatusBadge
              label={decision.verdict}
              tone={toneForVerdict(decision.verdict)}
            />
          </div>
          {decision.reason && (
            <p className="mt-1 text-xs text-muted-foreground">
              {decision.reason}
            </p>
          )}
        </>
      )}
    </PanelCard>
  );
}

function DetectedPiiCard({
  status,
  response,
  error,
}: {
  status: RightPanelProps["status"];
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}) {
  if (status === "pending") {
    return (
      <PanelCard title="Detected PII">
        <Skeleton className="h-5 w-40" />
      </PanelCard>
    );
  }
  const result =
    response?.trace.pii_detection ?? partialTraceFrom(error)?.pii_detection;
  if (!response && !result) {
    return (
      <PanelCard title="Detected PII">
        <EmptyState />
      </PanelCard>
    );
  }
  if (!result) {
    return (
      <PanelCard title="Detected PII">
        <p className="text-sm text-muted-foreground">
          PII detection not configured
        </p>
      </PanelCard>
    );
  }
  return (
    <PanelCard title="Detected PII">
      {result.entities.length === 0 ? (
        <p className="text-sm text-muted-foreground">No PII detected</p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {result.entities.map((entity, index) => (
            <li
              key={`${entity.entity_type}-${index}`}
              className="flex items-center justify-between text-sm"
            >
              <span className="font-medium text-foreground">
                {entity.entity_type}
              </span>
              <StatusBadge
                label={entity.risk_level}
                tone={toneForRiskLevel(entity.risk_level)}
              />
            </li>
          ))}
        </ul>
      )}
    </PanelCard>
  );
}

function GuardrailRow({
  label,
  result,
}: {
  label: string;
  result: GuardrailResult | null | undefined;
}) {
  return (
    <div className="flex flex-col gap-1 py-1.5">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium text-foreground">{label}</span>
        {result ? (
          <StatusBadge
            label={result.verdict}
            tone={toneForVerdict(result.verdict)}
          />
        ) : (
          <span className="text-xs text-muted-foreground">Not configured</span>
        )}
      </div>
      {result && result.findings.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {result.findings.map((f) => f.category).join(", ")}
        </p>
      )}
    </div>
  );
}

function GuardrailDecisionsCard({
  status,
  response,
  error,
}: {
  status: RightPanelProps["status"];
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}) {
  if (status === "pending") {
    return (
      <PanelCard title="Guardrail Decisions">
        <Skeleton className="h-5 w-full" />
      </PanelCard>
    );
  }
  if (!response && !error) {
    return (
      <PanelCard title="Guardrail Decisions">
        <EmptyState />
      </PanelCard>
    );
  }
  if (error) {
    return (
      <PanelCard title="Guardrail Decisions">
        <p className="text-sm text-destructive">{error.message}</p>
        <Separator className="my-2" />
        <GuardrailRow
          label="Input"
          result={partialTraceFrom(error)?.input_guardrail}
        />
      </PanelCard>
    );
  }
  return (
    <PanelCard title="Guardrail Decisions">
      <GuardrailRow label="Input" result={response!.trace.input_guardrail} />
      <Separator />
      <GuardrailRow label="Output" result={response!.trace.output_guardrail} />
    </PanelCard>
  );
}

function LatencyCard({
  status,
  response,
}: {
  status: RightPanelProps["status"];
  response: ChatResponse | undefined;
}) {
  if (status === "pending") {
    return (
      <PanelCard title="Latency">
        <Skeleton className="h-5 w-24" />
      </PanelCard>
    );
  }
  if (!response) {
    return (
      <PanelCard title="Latency">
        <EmptyState />
      </PanelCard>
    );
  }
  const rows: Array<[string, number | null]> = [
    ["Input guardrail", response.trace.input_guardrail?.latency_ms ?? null],
    ["Output guardrail", response.trace.output_guardrail?.latency_ms ?? null],
  ];
  return (
    <PanelCard title="Latency">
      <div className="flex items-center justify-between">
        <span className="text-sm text-muted-foreground">Total</span>
        <span className="text-lg font-semibold text-foreground">
          {formatLatency(response.latency_ms)}
        </span>
      </div>
      <Separator className="my-2" />
      <div className="flex flex-col gap-1">
        {rows.map(([label, value]) => (
          <div
            key={label}
            className="flex items-center justify-between text-xs"
          >
            <span className="text-muted-foreground">{label}</span>
            <span className="text-foreground">{formatLatency(value)}</span>
          </div>
        ))}
      </div>
    </PanelCard>
  );
}

function AuditIdCard({
  response,
  error,
}: {
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}) {
  const [copied, setCopied] = useState(false);
  // The global exception handler stamps every error envelope with the same
  // per-request id (backend/middleware/error_handler.py) — a blocked or
  // failed call still has a full audit trail, so surface it here too.
  const requestId = response?.request_id ?? error?.envelope?.error.request_id;

  if (!requestId) {
    return (
      <PanelCard title="Audit ID">
        <EmptyState />
      </PanelCard>
    );
  }

  const handleCopy = () => {
    void navigator.clipboard.writeText(requestId);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <PanelCard title="Audit ID">
      <button
        type="button"
        onClick={handleCopy}
        className="flex w-full items-center justify-between gap-2 rounded-md border border-border bg-muted px-3 py-2 font-mono text-xs text-foreground transition-colors hover:bg-secondary"
      >
        <span className="truncate">{requestId}</span>
        {copied ? (
          <Check className="h-3.5 w-3.5 text-success" />
        ) : (
          <Copy className="h-3.5 w-3.5 text-muted-foreground" />
        )}
      </button>
    </PanelCard>
  );
}
