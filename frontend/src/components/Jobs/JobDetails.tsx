import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { JobsService } from "@/client"
import { jobsReadJobOptions } from "@/client/@tanstack/react-query.gen"
import {
  DetailPanel,
  LiveFeedback,
  RetryCountdown,
} from "@/components/Common/DetailPanel"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Button } from "@/components/ui/button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { formatJobDate, isJobPending } from "./format"
import { jobKeys } from "./queryKeys"

/** Polled detail panel for one job, with redispatch while it's pending. */
export function JobDetails({
  jobId,
  onClose,
}: {
  jobId: string | null
  onClose: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const detail = useQuery({
    ...jobsReadJobOptions({ path: { job_id: jobId ?? "" } }),
    enabled: !!jobId,
    refetchInterval: 3000,
  })
  const dispatch = useMutation({
    mutationFn: (id: string) =>
      JobsService.dispatchJob({ path: { job_id: id } }),
    onSuccess: async ({ data }) => {
      if (data.error) showErrorToast(data.error)
      else showSuccessToast("Dispatch requested")
      await invalidate(cache, jobKeys)
    },
    onError: handleError.bind(showErrorToast),
  })
  const job = detail.data
  return (
    <DetailPanel
      open={!!jobId}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title="Job details"
      description={jobId ?? "Job status and attempts"}
    >
      <QueryState
        pending={detail.isPending}
        error={detail.isError}
        loadingMessage="Loading job…"
        errorMessage="Unable to load job details."
        onRetry={() => void detail.refetch()}
      />
      {job && (
        <>
          <LiveFeedback
            updatedAt={detail.dataUpdatedAt}
            fetching={detail.isFetching}
            error={detail.isError}
            interval={3}
          />
          <StatusBadge status={job.status} />
          <dl className="grid grid-cols-2 gap-3 break-words">
            <dt>Handler</dt>
            <dd>{job.handler}</dd>
            <dt>Actor</dt>
            <dd>{job.actor ?? "—"}</dd>
            <dt>Attempts</dt>
            <dd>
              {job.attempts}/{job.max_attempts}
            </dd>
            <dt>Created</dt>
            <dd>{formatJobDate(job.created_at)}</dd>
            <dt>Started</dt>
            <dd>{formatJobDate(job.started_at)}</dd>
            <dt>Finished</dt>
            <dd>{formatJobDate(job.finished_at)}</dd>
          </dl>
          {job.result && (
            <>
              <h3 className="font-medium">Result</h3>
              <pre className="overflow-auto rounded border p-3 text-sm">
                {JSON.stringify(job.result, null, 2)}
              </pre>
            </>
          )}
          {job.schedule_id && (
            <p className="text-sm break-all">Schedule: {job.schedule_id}</p>
          )}
          {job.retry_at && <RetryCountdown at={job.retry_at} />}
          {job.error && <ErrorNotice>{job.error}</ErrorNotice>}
          {isJobPending(job) && (
            <Button
              disabled={dispatch.isPending || detail.isError}
              onClick={() => dispatch.mutate(job.id)}
            >
              Redispatch job
            </Button>
          )}
        </>
      )}
    </DetailPanel>
  )
}
