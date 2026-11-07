import type { QueryKey } from "@tanstack/react-query"
import {
  apiKeysReadApiKeysQueryKey,
  apiKeysReadOwnApiKeysQueryKey,
  logsReadLogsQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { userKeys } from "@/hooks/useRbacCatalog"
import { allOf } from "@/lib/queryKeys"

/** API key changes affect key lists, service-account users and the audit log. */
export const apiKeyKeys: QueryKey[] = [
  allOf(apiKeysReadApiKeysQueryKey),
  allOf(apiKeysReadOwnApiKeysQueryKey),
  ...userKeys,
  allOf(logsReadLogsQueryKey),
]
