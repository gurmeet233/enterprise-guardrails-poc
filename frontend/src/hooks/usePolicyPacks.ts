import { useQuery } from "@tanstack/react-query";

import { getPolicyPacks } from "@/api/client";

export function usePolicyPacks() {
  return useQuery({
    queryKey: ["policy-packs"],
    queryFn: () => getPolicyPacks({ limit: 100 }),
    staleTime: 60_000,
  });
}
