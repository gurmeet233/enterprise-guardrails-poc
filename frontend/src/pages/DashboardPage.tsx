import { useState } from "react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { AuditLogTable } from "@/features/dashboard/AuditLogTable";
import { ExplainabilityPanel } from "@/features/dashboard/ExplainabilityPanel";
import { IndustrySelector } from "@/features/dashboard/IndustrySelector";
import { PipelineVisualization } from "@/features/dashboard/PipelineVisualization";
import { PromptInput } from "@/features/dashboard/PromptInput";
import { ResponseCard } from "@/features/dashboard/ResponseCard";
import { RightPanel } from "@/features/dashboard/RightPanel";
import { useChatSubmit } from "@/hooks/useChatSubmit";
import type { ApiError } from "@/api/client";
import type { Industry } from "@/types/common";

export function DashboardPage() {
  const [industry, setIndustry] = useState<Industry>("enterprise");
  const chat = useChatSubmit();

  const status = chat.isPending
    ? "pending"
    : chat.isSuccess
      ? "success"
      : chat.isError
        ? "error"
        : "idle";

  const handleSubmit = (prompt: string) => {
    chat.mutate({
      messages: [{ role: "user", content: prompt }],
      category: industry,
    });
  };

  return (
    <div className="mx-auto max-w-[1400px] px-6 py-8">
      <div className="mb-6 flex flex-col gap-1">
        <h1 className="text-xl font-semibold tracking-tight text-foreground">
          Runtime Governance Dashboard
        </h1>
        <p className="text-sm text-muted-foreground">
          Submit a prompt to run it through the full guardrail pipeline and
          inspect every decision.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-semibold text-foreground">
                Request
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-5">
              <IndustrySelector value={industry} onChange={setIndustry} />
              <PromptInput
                industry={industry}
                isPending={chat.isPending}
                onSubmit={handleSubmit}
              />
            </CardContent>
          </Card>

          <ResponseCard
            status={status}
            response={chat.data}
            error={chat.error as ApiError | undefined}
          />

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-semibold text-foreground">
                Processing Pipeline
              </CardTitle>
            </CardHeader>
            <CardContent>
              <PipelineVisualization
                status={status}
                response={chat.data}
                error={chat.error as ApiError | undefined}
              />
            </CardContent>
          </Card>
        </div>

        <RightPanel
          status={status}
          response={chat.data}
          error={chat.error as ApiError | undefined}
          industry={industry}
        />
      </div>

      <div className="mt-6">
        <ExplainabilityPanel
          status={status}
          response={chat.data}
          error={chat.error as ApiError | undefined}
        />
      </div>

      <div className="mt-6">
        <AuditLogTable highlightRequestId={chat.data?.request_id} />
      </div>
    </div>
  );
}
