import { useQuery } from "@tanstack/react-query"

import { AppsService } from "@/client"
import { appsReadMenuQueryKey } from "@/client/@tanstack/react-query.gen"
import useAuth from "@/hooks/useAuth"
import { fetchAllPages } from "@/lib/pagination"

export default function useAppsMenu() {
  const { can } = useAuth()
  return useQuery({
    // Own queryFn (it pages through the whole menu) but the generated key,
    // so invalidating appsReadMenuQueryKey refreshes it.
    queryKey: appsReadMenuQueryKey(),
    enabled: can("apps:read"),
    queryFn: ({ signal }) =>
      fetchAllPages(
        async (skip) =>
          (await AppsService.readMenu({ query: { skip, limit: 200 }, signal }))
            .data,
      ),
    refetchInterval: 60000,
  })
}
