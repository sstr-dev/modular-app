import type { QueryKey } from "@tanstack/react-query"
import {
  agentsListingQueryKey,
  agentsMessagesQueryKey,
  agentsReadQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { allOf } from "@/lib/queryKeys"

/** Every cached agent query: list, details and recent messages. */
export const agentKeys: QueryKey[] = [
  allOf(agentsListingQueryKey),
  allOf(agentsReadQueryKey),
  allOf(agentsMessagesQueryKey),
]
