import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { client } from "@/client/client.gen"
import type { Overview } from "@/components/Printers/PrinterDetails"
import useAuth from "@/hooks/useAuth"
import { getRpcClient } from "@/lib/rpc"
export function usePrinterOverview(page = 0, group = "", printerId?: string) {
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
  }, [user?.id, page, group, cache, enabled, canDetails, printerId])
  const overview = useQuery({
    queryKey: [
      "printer-dashboard",
      user?.id,
      page,
      group,
      canDetails,
      printerId,
    ],
    queryFn: async ({ signal }) => {
      const response = await client.request<{ 200: Overview }, unknown, true>({
        url: "/api/v1/printer-dashboard/",
        method: "GET",
        signal,
        query: {
          skip: page * 24,
          limit: 24,
          ...(group ? { group } : {}),
          ...(printerId ? { printer_id: printerId } : {}),
        },
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      })
      return response.data
    },
    enabled: enabled && !connected,
    refetchInterval: connected ? false : 5000,
  })
  return { overview, connected }
}
