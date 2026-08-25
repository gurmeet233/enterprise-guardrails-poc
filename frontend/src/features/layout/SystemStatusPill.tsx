import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useHealth } from "@/hooks/useHealth";
import { cn } from "@/lib/utils";

// Absorbs the original Phase-0 placeholder's job (prove the frontend can
// reach /health) as a small, persistent status indicator — Datadog/Cloudflare
// style — instead of a full-page JSON dump.
export function SystemStatusPill() {
  const { data, isError, isLoading } = useHealth();

  const state = isLoading ? "checking" : isError ? "down" : "operational";
  const dotClass = {
    checking: "bg-muted-foreground",
    down: "bg-destructive",
    operational: "bg-success",
  }[state];
  const label = {
    checking: "Checking gateway…",
    down: "Gateway unreachable",
    operational: `Operational — ${data?.app_env ?? "unknown"}`,
  }[state];

  return (
    <TooltipProvider delayDuration={200}>
      <Tooltip>
        <TooltipTrigger asChild>
          <div className="flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1.5 text-xs text-muted-foreground">
            <span
              className={cn(
                "h-1.5 w-1.5 rounded-full",
                dotClass,
                state === "operational" && "animate-pulse",
              )}
            />
            <span className="font-medium tracking-wide">
              {state === "operational" ? "System status" : label}
            </span>
          </div>
        </TooltipTrigger>
        <TooltipContent side="bottom">{label}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
