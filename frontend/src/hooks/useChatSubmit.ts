import { useMutation, useQueryClient } from "@tanstack/react-query";

import { postChat } from "@/api/client";
import type { ChatRequest } from "@/types/chat";

export function useChatSubmit() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: ChatRequest) => postChat(payload),
    onSuccess: () => {
      // A new chat turn writes guardrail-audit-log rows server-side —
      // refresh the dashboard's recent-requests table to reflect it.
      void queryClient.invalidateQueries({
        queryKey: ["guardrail-audit-logs"],
      });
    },
  });
}
