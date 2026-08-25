import { useQuery } from "@tanstack/react-query";

import { getGuardrailAuditLogs, type ListParams } from "@/api/client";

export function useAuditLogs(params: ListParams = { limit: 20 }) {
  return useQuery({
    queryKey: ["guardrail-audit-logs", params],
    queryFn: () => getGuardrailAuditLogs(params),
    refetchInterval: 15_000,
  });
}
