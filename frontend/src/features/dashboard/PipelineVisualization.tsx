import { AnimatePresence, motion } from "framer-motion";
import {
  Cpu,
  Gavel,
  ScanSearch,
  ShieldAlert,
  ShieldCheck,
  SquareArrowDown,
} from "lucide-react";

import { StatusBadge } from "@/components/StatusBadge";
import { cn } from "@/lib/utils";
import { formatLatency } from "@/lib/format";
import type { Tone } from "@/lib/format";
import {
  buildPipelineNodes,
  type PipelineNode,
  type PipelineNodeKey,
  type PipelineNodeState,
} from "@/features/dashboard/pipelineNodes";
import type { ApiError } from "@/api/client";
import type { ChatResponse } from "@/types/chat";

const NODE_ICONS: Record<PipelineNodeKey, typeof ShieldCheck> = {
  input: ShieldCheck,
  pii: ScanSearch,
  policy: Gavel,
  llm: Cpu,
  output: ShieldAlert,
  response: SquareArrowDown,
};

const STATE_TONE: Record<PipelineNodeState, Tone> = {
  idle: "neutral",
  pending: "neutral",
  passed: "success",
  flagged: "warning",
  blocked: "danger",
  escalated: "warning",
  unavailable: "danger",
  skipped: "neutral",
  "not-reached": "neutral",
};

const STATE_LABEL: Record<PipelineNodeState, string> = {
  idle: "Idle",
  pending: "Processing",
  passed: "Passed",
  flagged: "Flagged",
  blocked: "Blocked",
  escalated: "Escalated",
  unavailable: "Unavailable",
  skipped: "Disabled",
  "not-reached": "Not reached",
};

interface PipelineVisualizationProps {
  status: "idle" | "pending" | "success" | "error";
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}

export function PipelineVisualization({
  status,
  response,
  error,
}: PipelineVisualizationProps) {
  const nodes = buildPipelineNodes(status, response, error);

  return (
    <div className="flex flex-col">
      {nodes.map((node, index) => (
        <div key={node.key} className="flex flex-col">
          <PipelineNodeCard node={node} index={index} />
          {index < nodes.length - 1 && <Connector state={node.state} />}
        </div>
      ))}
    </div>
  );
}

function Connector({ state }: { state: PipelineNodeState }) {
  const isResolved = state !== "idle" && state !== "pending";
  return (
    <div className="flex h-6 items-center pl-6">
      <div
        className={cn("h-full w-px", isResolved ? "bg-border" : "bg-border/50")}
      />
    </div>
  );
}

function PipelineNodeCard({
  node,
  index,
}: {
  node: PipelineNode;
  index: number;
}) {
  const Icon = NODE_ICONS[node.key];
  const tone = STATE_TONE[node.state];
  const isPending = node.state === "pending";
  const isDimmed =
    node.state === "idle" ||
    node.state === "skipped" ||
    node.state === "not-reached";

  const iconToneClass = {
    success: "border-success/30 bg-success/10 text-success",
    warning: "border-warning/30 bg-warning/10 text-warning",
    danger: "border-destructive/30 bg-destructive/10 text-destructive",
    neutral: "border-border bg-muted text-muted-foreground",
  }[tone];

  return (
    <motion.div
      className={cn(
        "flex items-start gap-3 rounded-lg border border-transparent px-3 py-2.5 transition-colors",
        node.state === "blocked" && "border-destructive/20 bg-destructive/5",
      )}
      initial={false}
      animate={{ opacity: isDimmed ? 0.5 : 1 }}
    >
      <motion.div
        className={cn(
          "flex h-9 w-9 shrink-0 items-center justify-center rounded-full border",
          iconToneClass,
        )}
        animate={isPending ? { scale: [1, 1.08, 1] } : { scale: 1 }}
        transition={
          isPending
            ? {
                duration: 1.2,
                repeat: Infinity,
                delay: index * 0.12,
                ease: "easeInOut",
              }
            : { duration: 0.2 }
        }
      >
        <Icon className="h-4 w-4" strokeWidth={1.75} />
      </motion.div>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5 pt-0.5">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm font-medium text-foreground">
            {node.label}
          </span>
          <AnimatePresence mode="wait">
            <motion.span
              key={node.state}
              initial={{ opacity: 0, y: -2 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.15 }}
            >
              <StatusBadge label={STATE_LABEL[node.state]} tone={tone} />
            </motion.span>
          </AnimatePresence>
        </div>
        {node.detail && (
          <span className="truncate text-xs text-muted-foreground">
            {node.detail}
          </span>
        )}
        {node.latencyMs !== null && (
          <span className="text-xs text-muted-foreground">
            {formatLatency(node.latencyMs)}
          </span>
        )}
      </div>
    </motion.div>
  );
}
