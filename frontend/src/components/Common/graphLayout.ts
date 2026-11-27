import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { AxiosError } from "axios"
import { useRef } from "react"
import { GraphLayoutsService, type LayoutPublic } from "@/client"
import {
  graphLayoutsLayoutConfigOptions,
  graphLayoutsReadLayoutOptions,
  graphLayoutsReadLayoutQueryKey,
} from "@/client/@tanstack/react-query.gen"
import useCustomToast from "@/hooks/useCustomToast"
import { getErrorMessage } from "@/utils"

export type Positions = Record<string, { x: number; y: number }>

const storageName = (key: string) => `graph-positions:${key}`

function readLocal(key: string): Positions {
  try {
    return JSON.parse(localStorage.getItem(storageName(key)) ?? "{}")
  } catch {
    return {}
  }
}

/**
 * Dragged positions of one graph view: kept in this browser, or on the
 * server when "Store graph layouts on the server" is on (settings → Graphs).
 * Without `key` nothing is kept. `ready` turns true once the saved positions
 * are known, so the graph is laid out once with them.
 */
export function useGraphLayout(key?: string) {
  const cache = useQueryClient()
  const { showErrorToast } = useCustomToast()
  const config = useQuery({
    ...graphLayoutsLayoutConfigOptions(),
    enabled: Boolean(key),
    staleTime: 60_000,
    retry: false,
  })
  const server = config.data?.server === true
  const remote = useQuery({
    ...graphLayoutsReadLayoutOptions({ path: { view: key ?? "none" } }),
    enabled: Boolean(key) && server,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  })
  // Read-only users may drag, but their positions are not saved; say it once.
  const warned = useRef(false)
  const save = useMutation({
    mutationFn: (positions: Positions) =>
      GraphLayoutsService.layoutsSaveLayout({
        path: { view: key ?? "" },
        body: { positions },
      }),
    onSuccess: ({ data }) =>
      cache.setQueryData<LayoutPublic>(
        graphLayoutsReadLayoutQueryKey({ path: { view: key ?? "" } }),
        data,
      ),
    onError: (error) => {
      if (warned.current) return
      warned.current = true
      showErrorToast(
        error instanceof AxiosError && error.response?.status === 403
          ? "The layout is not saved: you may not change this graph."
          : getErrorMessage(error),
      )
    },
  })
  const reset = useMutation({
    mutationFn: () =>
      GraphLayoutsService.layoutsResetLayout({ path: { view: key ?? "" } }),
    onSuccess: () =>
      cache.setQueryData<LayoutPublic>(
        graphLayoutsReadLayoutQueryKey({ path: { view: key ?? "" } }),
        { view: key ?? "", positions: {} },
      ),
    onError: (error) => showErrorToast(getErrorMessage(error)),
  })
  const ready =
    !key ||
    config.isError ||
    (config.isSuccess && (!server || remote.isSuccess || remote.isError))
  const positions: Positions = !key
    ? {}
    : server
      ? (remote.data?.positions ?? {})
      : readLocal(key)
  return {
    ready,
    server,
    positions,
    count: Object.keys(positions).length,
    save: (next: Positions) => {
      if (!key) return
      const merged = { ...positions, ...next }
      if (server) save.mutate(merged)
      else localStorage.setItem(storageName(key), JSON.stringify(merged))
    },
    reset: async () => {
      if (!key) return
      if (server) await reset.mutateAsync()
      else localStorage.removeItem(storageName(key))
    },
  }
}
