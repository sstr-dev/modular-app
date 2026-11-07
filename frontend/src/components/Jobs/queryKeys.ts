import type { QueryKey } from "@tanstack/react-query"
import {
  jobsListEventsQueryKey,
  jobsListHandlersQueryKey,
  jobsListJobsQueryKey,
  jobsListRulesQueryKey,
  jobsListSchedulesQueryKey,
  jobsReadJobQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { allOf } from "@/lib/queryKeys"

/** Every cached jobs query: jobs, rules, schedules and handler/event choices. */
export const jobKeys: QueryKey[] = [
  allOf(jobsListJobsQueryKey),
  allOf(jobsReadJobQueryKey),
  allOf(jobsListRulesQueryKey),
  allOf(jobsListSchedulesQueryKey),
  allOf(jobsListHandlersQueryKey),
  allOf(jobsListEventsQueryKey),
]
