import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { blockedStageFrom } from "@/features/dashboard/pipelineNodes";
import type { ApiError } from "@/api/client";
import type { ChatResponse } from "@/types/chat";

// Only the output guardrail runs *after* the model replies — every other
// blocking/erroring stage happens before the model is ever called. Wrong
// wording here would be actively misleading for exactly the case this
// card matters most: demonstrating that the output guardrail can catch
// something the model already said.
function noResponseReason(error: ApiError): string {
  const mapped = blockedStageFrom(error);
  if (mapped?.key === "output") {
    return "The model generated a reply, but the output guardrail blocked it before it reached you. See Explainability below for why.";
  }
  if (mapped?.key === "llm") {
    return "The model failed to generate a reply. See Explainability below for why.";
  }
  if (mapped?.state === "escalated") {
    return "This request needs human sign-off before it can proceed — the model was never called. See Explainability below for why.";
  }
  return "No response was generated — the request was blocked before reaching the model. See Explainability below for why.";
}

interface ResponseCardProps {
  status: "idle" | "pending" | "success" | "error";
  response: ChatResponse | undefined;
  error: ApiError | undefined;
}

// The one thing every other panel on this page assumes the user can
// already see: the model's actual reply. `PipelineVisualization`'s final
// "response" node only ever showed a character count (see
// pipelineNodes.ts's `nodesFromResponse`), never the text itself — this is
// the card that actually renders `ChatResponse.reply`.
export function ResponseCard({ status, response, error }: ResponseCardProps) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-semibold text-foreground">
          Response
        </CardTitle>
      </CardHeader>
      <CardContent>
        {status === "idle" && (
          <p className="text-sm text-muted-foreground">
            Submit a prompt to see the assistant's response.
          </p>
        )}
        {status === "pending" && (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-5/6" />
            <Skeleton className="h-4 w-2/3" />
          </div>
        )}
        {status === "error" && error && (
          <p className="text-sm text-muted-foreground">
            {noResponseReason(error)}
          </p>
        )}
        {status === "success" && response && (
          <p className="whitespace-pre-wrap text-sm text-foreground">
            {response.reply}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
