import { useQuery } from "@tanstack/react-query"

import { type ApplicationMenuItem, AppsService } from "@/client"
import useAuth from "@/hooks/useAuth"

export default function useAppsMenu() {
  const { user, can } = useAuth()
  return useQuery({
    queryKey: ["apps_menu", user?.id],
    enabled: can("apps:read"),
    queryFn: async () => {
      const apps: ApplicationMenuItem[] = []
      let count = 0
      do {
        const { data } = await AppsService.readMenu({
          query: { skip: apps.length, limit: 200 },
        })
        if (!data.data.length) break
        apps.push(...data.data)
        count = data.count
      } while (apps.length < count)
      return apps
    },
    refetchInterval: 60000,
  })
}
