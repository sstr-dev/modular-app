import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { PrintersService } from "@/client"
import type { Overview } from "@/components/Printers/Details/shared"
import useAuth from "@/hooks/useAuth"
import { getRpcClient } from "@/lib/rpc"
export function usePrinterOverview(
  page = 0,
  group = "",
  printerId?: string,
  includeInactive = false,
) {
  const { user, can } = useAuth()
  const canDetails = can("printers:details")
  const enabled = can("printers:read") && (!printerId || canDetails)
  const [connected, setConnected] = useState(false)
  const cache = useQueryClient()
  useEffect(() => {
    setConnected(false)
    if (!user?.id || !enabled) return
    const queryKey = [
      "printer-dashboard",
      user.id,
      page,
      group,
      canDetails,
      printerId,
      includeInactive,
    ]
    let latest: Overview | undefined
    const rpc = getRpcClient(user.id)
    return rpc.subscribe(
      "printers.subscribe",
      {
        skip: page * 24,
        limit: 24,
        ...(group ? { group } : {}),
        ...(printerId ? { printer_id: printerId } : {}),
        ...(includeInactive ? { include_inactive: true } : {}),
      },
      (value) => {
        const frame = value as Overview & {
          type: string
          removed?: string[]
          order?: string[]
        }
        if (frame.type === "snapshot")
          latest = {
            data: frame.data,
            count: frame.count,
            live_available: frame.live_available,
          }
        else if (
          latest &&
          frame.type === "update" &&
          frame.order &&
          frame.removed
        ) {
          const rows = new Map(
            latest.data.map((printer) => [printer.id, printer]),
          )
          for (const id of frame.removed) rows.delete(id)
          for (const printer of frame.data) rows.set(printer.id, printer)
          latest = {
            data: frame.order.map((id) => rows.get(id)!).filter(Boolean),
            count: frame.count,
            live_available: frame.live_available,
          }
        } else return
        void cache.cancelQueries({ queryKey, exact: true })
        cache.setQueryData(queryKey, latest)
      },
      setConnected,
    )
  }, [
    user?.id,
    page,
    group,
    cache,
    enabled,
    canDetails,
    printerId,
    includeInactive,
  ])
  const overview = useQuery({
    queryKey: [
      "printer-dashboard",
      user?.id,
      page,
      group,
      canDetails,
      printerId,
      includeInactive,
    ],
    queryFn: async ({ signal }) =>
      (
        await PrintersService.readDashboard({
          signal,
          query: {
            skip: page * 24,
            limit: 24,
            ...(group ? { group } : {}),
            ...(printerId ? { printer_id: printerId } : {}),
            ...(includeInactive ? { include_inactive: true } : {}),
          },
        })
      ).data,
    enabled: enabled && !connected,
    refetchInterval: connected ? false : 5000,
  })
  return { overview, connected }
}
