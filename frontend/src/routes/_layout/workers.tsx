import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { RefreshCw } from "lucide-react"
import { useId, useState } from "react"

import {
  type RevokeTask,
  UsersService,
  WorkersService,
  type WorkerTask,
} from "@/client"
import {
  appsReadApplicationsQueryKey,
  appsReadJobsQueryKey,
  workersReadTaskOptions,
  workersReadTaskQueryKey,
  workersReadTasksOptions,
  workersReadTasksQueryKey,
  workersReadWorkersOptions,
  workersReadWorkersQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import {
  DetailPanel,
  LiveFeedback,
  RetryCountdown,
} from "@/components/Common/DetailPanel"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { SavedFilters, useSavedFilters } from "@/components/Common/SavedFilters"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import useWorkerEvents from "@/hooks/useWorkerEvents"
import { allOf } from "@/lib/queryKeys"
import { handleError } from "@/utils"

export const Route = createFileRoute("/_layout/workers")({
  staticData: { breadcrumb: "Workers" },
  component: Workers,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Workers" }],
  }),
})
const states: WorkerTask["state"][] = [
  "queued",
  "reserved",
  "scheduled",
  "active",
  "retrying",
  "succeeded",
  "failed",
  "cancelled",
  "unknown",
]
const date = (value: number) => new Date(value * 1000).toLocaleString()

function Workers() {
  const { user } = useAuth()
  const client = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const filterId = useId()
  const [target, setTarget] = useState<RevokeTask | null>(null)
  const savedFilters = useSavedFilters("worker-tasks", user?.id, {
    state: "",
    page: "0",
  })
  const page = Math.max(0, Number.parseInt(savedFilters.filters.page, 10) || 0)
  const state = states.includes(
    savedFilters.filters.state as WorkerTask["state"],
  )
    ? (savedFilters.filters.state as WorkerTask["state"])
    : ""
  const setPage = (value: number) =>
    savedFilters.setFilters({ ...savedFilters.filters, page: String(value) })
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null)
  const allowed = !!user?.is_superuser
  const snapshot = useQuery({
    ...workersReadWorkersOptions(),
    enabled: allowed,
    refetchInterval: 15000,
    retry: false,
  })
  const tasks = useQuery({
    ...workersReadTasksOptions({
      query: { skip: page * 50, limit: 50, ...(state ? { state } : {}) },
    }),
    enabled: allowed,
    refetchInterval: 15000,
    retry: false,
  })
  const detail = useQuery({
    ...workersReadTaskOptions({ path: { task_id: selectedTaskId ?? "" } }),
    enabled: allowed && !!selectedTaskId,
    refetchInterval: (query) => {
      const state = query.state.data?.state
      return state === "succeeded" ||
        state === "failed" ||
        state === "cancelled"
        ? false
        : 3000
    },
    retry: false,
  })
  const live = useWorkerEvents(snapshot.data?.events_url, allowed)
  const refresh = async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: workersReadWorkersQueryKey() }),
      client.invalidateQueries({ queryKey: allOf(workersReadTasksQueryKey) }),
      client.invalidateQueries({ queryKey: allOf(workersReadTaskQueryKey) }),
    ])
  }
  const revoke = useMutation({
    mutationFn: (body: RevokeTask) => WorkersService.revokeTask({ body }),
    onSuccess: ({ data }) => {
      showSuccessToast(data.message)
      setTarget(null)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: async () => {
      await Promise.all([
        refresh(),
        client.invalidateQueries({ queryKey: allOf(appsReadJobsQueryKey) }),
        client.invalidateQueries({
          queryKey: allOf(appsReadApplicationsQueryKey),
        }),
      ])
    },
  })
  const columns: DataTableColumn<WorkerTask>[] = [
    {
      accessorKey: "name",
      header: "Task",
      cell: ({ row }) => (
        <div>
          <p className="font-medium">{row.original.name}</p>
          <p className="break-all font-mono text-xs text-muted-foreground">
            {row.original.id}
          </p>
        </div>
      ),
    },
    {
      accessorKey: "state",
      header: "Status",
      cell: ({ row }) => (
        <div className="flex flex-wrap gap-2">
          <StatusBadge status={row.original.state} />
          {row.original.cancel_requested && (
            <Badge variant="outline">Cancellation requested</Badge>
          )}
        </div>
      ),
    },
    {
      accessorKey: "worker_name",
      header: "Worker",
      cell: ({ row }) => row.original.worker_name || "Not assigned",
    },
    {
      accessorKey: "updated_at",
      header: "Updated",
      cell: ({ row }) => date(row.original.updated_at),
    },
    {
      accessorKey: "attempt",
      header: "Attempt",
      cell: ({ row }) => (row.original.attempt ?? 0) + 1,
    },
    {
      id: "duration",
      header: "Elapsed",
      cell: ({ row }) => {
        const task = row.original
        if (!task.started_at) return "—"
        const end =
          task.finished_at ??
          (task.state === "unknown" ? task.updated_at : Date.now() / 1000)
        return `${Math.max(0, Math.round(end - task.started_at))} s`
      },
    },
    {
      id: "details",
      header: "Details",
      cell: ({ row }) => (
        <Button
          variant="link"
          onClick={() => setSelectedTaskId(row.original.id)}
        >
          Task details
        </Button>
      ),
    },
    {
      accessorKey: "eta",
      header: "Scheduled for",
      cell: ({ row }) =>
        row.original.eta ? new Date(row.original.eta).toLocaleString() : "—",
    },
    {
      accessorKey: "progress",
      header: "Progress",
      cell: ({ row }) =>
        row.original.progress == null ? (
          "—"
        ) : (
          <div className="flex items-center gap-2">
            <progress
              max={100}
              value={row.original.progress}
              aria-label={`Progress for ${row.original.name}`}
              className="h-2 w-20"
            />
            <span>{row.original.progress}%</span>
          </div>
        ),
    },
    {
      id: "actions",
      header: "Actions",
      cell: ({ row }) => {
        const task = row.original
        const cancellable =
          ["queued", "reserved", "scheduled", "retrying"].includes(
            task.state,
          ) ||
          (task.state === "active" && task.name === "app.apps.run_job")
        return (
          cancellable && (
            <Button
              variant="outline"
              size="sm"
              disabled={
                task.cancel_requested || revoke.isPending || tasks.isError
              }
              onClick={() =>
                setTarget({ task_id: task.id, worker: task.worker_name })
              }
            >
              Cancel task
            </Button>
          )
        )
      },
    },
  ]
  if (!allowed) return <p role="alert">Superuser access required.</p>

  return (
    <div className="space-y-6">
      <PageHeader
        title="Workers"
        description="Worker presence, current tasks and temporary task status."
        actions={
          <div className="flex items-center gap-2">
            <Badge
              variant={live === "live" ? "secondary" : "outline"}
              role="status"
            >
              {live === "live"
                ? "Live"
                : live === "unauthorized"
                  ? "Access expired"
                  : "Polling · reconnecting"}
            </Badge>
            <Button
              variant="outline"
              disabled={snapshot.isFetching || tasks.isFetching}
              onClick={() => {
                void refresh()
              }}
            >
              <RefreshCw />
              Refresh
            </Button>
          </div>
        }
      />
      <p className="text-sm text-muted-foreground">
        Live updates with a 15-second polling fallback. Offline means the worker
        lease expired or the worker stopped; it does not prove that its tasks
        failed.
      </p>
      <QueryState
        pending={snapshot.isPending}
        error={snapshot.isError}
        loadingMessage="Loading worker registry…"
        errorMessage="Worker registry unavailable. Displayed data may be outdated."
      />
      {snapshot.data && (
        <>
          <p className="text-sm text-muted-foreground">
            Last snapshot: {date(snapshot.data.observed_at)} · Worker metadata
            expires {Math.round(snapshot.data.retention_seconds / 3600)} hours
            after the last update.
          </p>
          {snapshot.data.workers.length === 0 && (
            <p className="rounded-lg border p-6 text-muted-foreground">
              No worker registrations. Start or restart workers with the current
              configuration.
            </p>
          )}
          <div className="grid gap-4 xl:grid-cols-2">
            {snapshot.data.workers.map((worker) => (
              <section
                key={worker.id}
                className="space-y-3 rounded-lg border p-4"
                aria-label={worker.name}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="break-all font-semibold">{worker.name}</h2>
                  <Badge
                    variant={
                      worker.state === "offline" ? "outline" : "secondary"
                    }
                  >
                    {worker.state}
                  </Badge>
                </div>
                <p className="break-all font-mono text-xs text-muted-foreground">
                  {worker.id}
                </p>
                <dl className="flex flex-wrap gap-5 text-sm">
                  <div>
                    <dt className="text-muted-foreground">Concurrency</dt>
                    <dd>{worker.concurrency}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">
                      Active at last heartbeat
                    </dt>
                    <dd>{worker.active_tasks}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Tasks processed</dt>
                    <dd>{worker.processed}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Started</dt>
                    <dd>{date(worker.started_at)}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Last seen</dt>
                    <dd>{date(worker.last_seen)}</dd>
                  </div>
                </dl>
                <p className="text-sm">
                  Queues: {worker.queues.join(", ") || "—"}
                </p>
                <details className="text-sm">
                  <summary className="cursor-pointer">
                    Registered task types ({worker.task_types.length})
                  </summary>
                  <ul className="mt-2 space-y-1">
                    {worker.task_types.map((name) => (
                      <li key={name} className="break-all font-mono text-xs">
                        {name}
                      </li>
                    ))}
                  </ul>
                </details>
              </section>
            ))}
          </div>
        </>
      )}
      <section className="space-y-3" aria-label="Tasks">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">Tasks</h2>
          <div className="flex items-center gap-2">
            <label htmlFor={filterId} className="text-sm">
              Status
            </label>
            <select
              id={filterId}
              className="h-9 rounded-md border bg-background px-3 text-sm"
              value={state}
              onChange={(event) => {
                savedFilters.setFilters({
                  state: event.target.value,
                  page: "0",
                })
              }}
            >
              <option value="">All statuses</option>
              {states.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>
        </div>
        <SavedFilters state={savedFilters} />
        <LiveFeedback
          updatedAt={tasks.dataUpdatedAt}
          fetching={tasks.isFetching}
          error={tasks.isError}
          interval={15}
          live={live}
        />
        <QueryState
          pending={tasks.isPending}
          error={tasks.isError}
          loadingMessage="Loading tasks…"
          errorMessage="Task tracking unavailable. Displayed data may be outdated."
        />
        {tasks.data && (
          <>
            <p className="text-sm text-muted-foreground">
              Temporary metadata in Redis/Valkey, expiring after{" "}
              {Math.round(tasks.data.retention_seconds / 3600)} hours without
              updates. No arguments, results or SQL history. Unknown tasks lost
              their worker lease.
            </p>
            <DataTable
              columns={columns}
              data={tasks.data.data}
              manualPagination
              emptyMessage="No tasks in this view."
            />
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-muted-foreground">
                {tasks.data.count} retained tasks · Page {page + 1}
              </p>
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  disabled={page === 0 || tasks.isFetching}
                  onClick={() => setPage(page - 1)}
                >
                  Previous
                </Button>
                <Button
                  variant="outline"
                  disabled={
                    (page + 1) * 50 >= tasks.data.count || tasks.isFetching
                  }
                  onClick={() => setPage(page + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </section>
      <DetailPanel
        open={!!selectedTaskId}
        onOpenChange={(open) => {
          if (!open) setSelectedTaskId(null)
        }}
        title="Task details"
        description={selectedTaskId ?? ""}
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
        {detail.data && (
          <>
            <h2 className="break-all font-semibold">{detail.data.name}</h2>
            <div role="status" aria-live="polite">
              <StatusBadge status={detail.data.state} />
              {detail.data.cancel_requested && (
                <span> Cancellation requested</span>
              )}
            </div>
            <dl className="space-y-3 text-sm">
              <div>
                <dt>Worker</dt>
                <dd>{detail.data.worker_name || "Not assigned"}</dd>
              </div>
              <div>
                <dt>Created</dt>
                <dd>{date(detail.data.created_at)}</dd>
              </div>
              <div>
                <dt>Started</dt>
                <dd>
                  {detail.data.started_at ? date(detail.data.started_at) : "—"}
                </dd>
              </div>
              <div>
                <dt>Finished</dt>
                <dd>
                  {detail.data.finished_at
                    ? date(detail.data.finished_at)
                    : "—"}
                </dd>
              </div>
              <div>
                <dt>Retries</dt>
                <dd>{detail.data.attempt}</dd>
              </div>
            </dl>
            {detail.data.progress != null && (
              <div>
                <progress
                  className="w-full"
                  max={100}
                  value={detail.data.progress}
                  aria-label="Task progress"
                />
                <span>{detail.data.progress}%</span>
              </div>
            )}
            {detail.data.retry_at && (
              <RetryCountdown at={detail.data.retry_at} />
            )}
            {detail.data.error && (
              <p role="alert" className="text-destructive">
                {detail.data.error}
              </p>
            )}
            {(["queued", "reserved", "scheduled", "retrying"].includes(
              detail.data.state,
            ) ||
              (detail.data.state === "active" &&
                detail.data.name === "app.apps.run_job")) && (
              <Button
                variant="outline"
                disabled={
                  detail.isError ||
                  detail.data.cancel_requested ||
                  revoke.isPending
                }
                onClick={() =>
                  setTarget({
                    task_id: detail.data.id,
                    worker: detail.data.worker_name,
                  })
                }
              >
                Cancel task
              </Button>
            )}
          </>
        )}
      </DetailPanel>
      <ConfirmDialog
        open={target !== null}
        onOpenChange={(open) => {
          if (!open) setTarget(null)
        }}
        title="Cancel task?"
        description={
          <>
            Request cancellation of {target?.task_id}. Running application jobs
            stop at the next safe checkpoint. Work already completing may still
            succeed; no worker process is terminated.
          </>
        }
        confirmLabel="Cancel task"
        cancelLabel="Keep task"
        pending={revoke.isPending}
        destructive
        onConfirm={() => {
          if (target) revoke.mutate(target)
        }}
      />
    </div>
  )
}
