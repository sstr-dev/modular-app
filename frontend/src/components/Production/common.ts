import type { QueryClient } from "@tanstack/react-query"
import {
  printersListLogQueryKey,
  productionGetProjectQueryKey,
  productionListDispatchesQueryKey,
  productionListProjectsQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { allOf, invalidate } from "@/lib/queryKeys"

export const projectStatuses = {
  draft: "Draft",
  active: "Active",
  paused: "Paused",
  completed: "Completed",
} as const

export const dispatchStatuses: Record<string, string> = {
  sending: "Sending",
  printing: "Printing",
  awaiting_confirmation: "Awaiting confirmation",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
}

export const projectVariant = (status: string) =>
  ({ active: "info", paused: "warning", completed: "success" })[status] as
    | "info"
    | "warning"
    | "success"
    | undefined

export const dispatchVariant = (status: string) =>
  ({
    sending: "info",
    printing: "info",
    awaiting_confirmation: "warning",
    completed: "success",
    failed: "danger",
    cancelled: "secondary",
  })[status] as "info" | "warning" | "success" | "danger" | "secondary"

/** Refresh every production view plus printer state after a change. */
export const refreshProduction = (cache: QueryClient) =>
  invalidate(cache, [
    allOf(productionListProjectsQueryKey),
    allOf(productionGetProjectQueryKey),
    allOf(productionListDispatchesQueryKey),
    allOf(printersListLogQueryKey),
    ["printer-dashboard"],
  ])
