import type { JobPublic } from "@/client"

/** Job timestamps are Unix seconds. */
export const formatJobDate = (at: number | null) =>
  at === null ? "—" : new Date(at * 1000).toLocaleString()

export const isJobPending = (job: JobPublic) =>
  ["queued", "retrying"].includes(job.status)
