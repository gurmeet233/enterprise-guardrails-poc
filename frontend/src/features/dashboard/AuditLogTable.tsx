import { StatusBadge } from "@/components/StatusBadge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useAuditLogs } from "@/hooks/useAuditLogs";
import { formatTimestamp, toneForVerdict, truncateId } from "@/lib/format";
import { cn } from "@/lib/utils";
import {
  PIPELINE_NODE_LABELS,
  type PipelineNodeKey,
} from "@/features/dashboard/pipelineNodes";

interface AuditLogTableProps {
  highlightRequestId?: string;
}

function stageLabel(stage: string): string {
  return PIPELINE_NODE_LABELS[stage as PipelineNodeKey] ?? stage;
}

function detailSummary(details: Record<string, unknown>): string | null {
  if (typeof details.reason === "string" && details.reason)
    return details.reason;
  if (Array.isArray(details.findings) && details.findings.length > 0) {
    return details.findings
      .map((f: { category?: string }) => f.category)
      .join(", ");
  }
  if (details.error_message && typeof details.error_message === "string")
    return details.error_message;
  return null;
}

export function AuditLogTable({ highlightRequestId }: AuditLogTableProps) {
  const { data: logs, isLoading, isError } = useAuditLogs({ limit: 25 });

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between pb-3">
        <CardTitle className="text-sm font-semibold text-foreground">
          Recent Requests
        </CardTitle>
        <span className="text-xs text-muted-foreground">
          One row per pipeline stage · refreshes every 15s
        </span>
      </CardHeader>
      <CardContent className="p-0">
        {isLoading ? (
          <div className="flex flex-col gap-2 p-6">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-8 w-full" />
            ))}
          </div>
        ) : isError ? (
          <p className="p-6 text-sm text-destructive">
            Failed to load audit log.
          </p>
        ) : !logs || logs.length === 0 ? (
          <p className="p-6 text-sm text-muted-foreground">
            No requests recorded yet.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Time</TableHead>
                <TableHead>Audit ID</TableHead>
                <TableHead>Stage</TableHead>
                <TableHead>Provider</TableHead>
                <TableHead>Verdict</TableHead>
                <TableHead>Detail</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {logs.map((log) => (
                <TableRow
                  key={log.id}
                  className={cn(
                    log.request_id === highlightRequestId && "bg-secondary/60",
                  )}
                >
                  <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                    {formatTimestamp(log.created_at)}
                  </TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground">
                    {truncateId(log.request_id)}
                  </TableCell>
                  <TableCell className="text-xs font-medium text-foreground">
                    {stageLabel(log.stage)}
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {log.provider_name}
                  </TableCell>
                  <TableCell>
                    <StatusBadge
                      label={log.verdict}
                      tone={toneForVerdict(log.verdict)}
                    />
                  </TableCell>
                  <TableCell className="max-w-[280px] truncate text-xs text-muted-foreground">
                    {detailSummary(log.details) ?? "—"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
