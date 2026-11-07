import { useQuery } from "@tanstack/react-query"
import type { WorkerTask } from "@/client"
import { workersReadTaskOptions } from "@/client/@tanstack/react-query.gen"
import {
  DetailPanel,
  LiveFeedback,
  RetryCountdown,
} from "@/components/Common/DetailPanel"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import type useWorkerEvents from "@/hooks/useWorkerEvents"
import { formatSeconds, isCancellable } from "./tasks"

const finished = (state?: WorkerTask["state"]) =>
  state === "succeeded" || state === "failed" || state === "cancelled"

/** Side panel for one task; polls until the task has finished. */
export function TaskDetails({
  taskId,
  live,
  cancelDisabled,
  onClose,
  onCancel,
}: {
  taskId: string | null
  live: ReturnType<typeof useWorkerEvents>
  cancelDisabled: boolean
  onClose: () => void
  onCancel: (task: WorkerTask) => void
}) {
  const detail = useQuery({
    ...workersReadTaskOptions({ path: { task_id: taskId ?? "" } }),
    enabled: !!taskId,
    refetchInterval: (query) =>
      finished(query.state.data?.state) ? false : 3000,
    retry: false,
  })
  const task = detail.data
  return (
    <DetailPanel
      open={!!taskId}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title="Task details"
      description={taskId ?? ""}
    >
      <LiveFeedback
        updatedAt={detail.dataUpdatedAt}
        fetching={detail.isFetching}
        error={detail.isError}
        interval={3}
        live={live}
      />
      <QueryState
        pending={detail.isPending}
        error={detail.isError}
        loadingMessage="Loading task…"
        errorMessage="Task unavailable or expired. Previous data may be outdated."
        onRetry={() => void detail.refetch()}
      />
      {task && (
        <>
          <h2 className="break-all font-semibold">{task.name}</h2>
          <div role="status" aria-live="polite">
            <StatusBadge status={task.state} />
            {task.cancel_requested && <span> Cancellation requested</span>}
          </div>
          <dl className="space-y-3 text-sm">
            {(
              [
                ["Worker", task.worker_name || "Not assigned"],
                ["Created", formatSeconds(task.created_at)],
                [
                  "Started",
                  task.started_at ? formatSeconds(task.started_at) : "—",
                ],
                [
                  "Finished",
                  task.finished_at ? formatSeconds(task.finished_at) : "—",
                ],
                ["Retries", task.attempt],
              ] as const
            ).map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          {task.progress != null && (
            <div className="flex items-center gap-3">
              <Progress value={task.progress} aria-label="Task progress" />
              <span className="text-sm tabular-nums">{task.progress}%</span>
            </div>
          )}
          {task.retry_at && <RetryCountdown at={task.retry_at} />}
          {task.error && <ErrorNotice>{task.error}</ErrorNotice>}
          {isCancellable(task) && (
            <Button
              variant="outline"
              disabled={
                detail.isError || task.cancel_requested || cancelDisabled
              }
              onClick={() => onCancel(task)}
            >
              Cancel task
            </Button>
          )}
        </>
      )}
    </DetailPanel>
  )
}
