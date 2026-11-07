import type { QueryKey } from "@tanstack/react-query"
import {
  appsReadApplicationsQueryKey,
  appsReadJobsQueryKey,
  appsReadMenuQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { allOf } from "@/lib/queryKeys"

/** App changes affect the catalog, the launcher menu and job lists. */
export const appKeys: QueryKey[] = [
  allOf(appsReadApplicationsQueryKey),
  allOf(appsReadMenuQueryKey),
  allOf(appsReadJobsQueryKey),
]
