import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { RefreshCw, ServerOff } from "lucide-react"
import { useId, useState } from "react"

import {
  type RevokeTask,
  UsersService,
  WorkersService,
  type WorkerTask,
} from "@/client"
import {
  workersReadTaskQueryKey,
  workersReadTasksOptions,
  workersReadTasksQueryKey,
  workersReadWorkersOptions,
  workersReadWorkersQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { appKeys } from "@/components/Apps/queryKeys"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable } from "@/components/Common/DataTable"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { EmptyState } from "@/components/Common/EmptyState"
import { AccessNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { SavedFilters, useSavedFilters } from "@/components/Common/SavedFilters"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { NativeSelect } from "@/components/ui/native-select"
import { TaskDetails } from "@/components/Workers/TaskDetails"
import { taskColumns } from "@/components/Workers/taskColumns"
import { formatSeconds, TASK_STATES } from "@/components/Workers/tasks"
import { WorkerCard } from "@/components/Workers/WorkerCard"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import useWorkerEvents from "@/hooks/useWorkerEvents"
import { allOf, invalidate } from "@/lib/queryKeys"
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
  const state = TASK_STATES.includes(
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
  const live = useWorkerEvents(snapshot.data?.events_url, allowed)
  const refresh = () =>
    invalidate(client, [
      workersReadWorkersQueryKey(),
      allOf(workersReadTasksQueryKey),
      allOf(workersReadTaskQueryKey),
    ])
  const revoke = useMutation({
    mutationFn: (body: RevokeTask) => WorkersService.revokeTask({ body }),
    onSuccess: ({ data }) => {
      showSuccessToast(data.message)
      setTarget(null)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: async () => {
      // Cancelling an app job also changes the app's job list.
      await Promise.all([refresh(), invalidate(client, appKeys)])
    },
  })
  const columns = taskColumns({
    onDetails: (task) => setSelectedTaskId(task.id),
    onCancel: (task) =>
      setTarget({ task_id: task.id, worker: task.worker_name }),
    cancelDisabled: revoke.isPending || tasks.isError,
  })
  if (!allowed) return <AccessNotice>Superuser access required.</AccessNotice>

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
            Last snapshot: {formatSeconds(snapshot.data.observed_at)} · Worker
            metadata expires{" "}
            {Math.round(snapshot.data.retention_seconds / 3600)} hours after the
            last update.
          </p>
          {snapshot.data.workers.length === 0 && (
            <EmptyState
              icon={ServerOff}
              title="No worker registrations"
              description="Start or restart workers with the current configuration."
            />
          )}
          <div className="grid gap-4 xl:grid-cols-2">
            {snapshot.data.workers.map((worker) => (
              <WorkerCard key={worker.id} worker={worker} />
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
            <NativeSelect
              id={filterId}
              wrapperClassName="w-auto"
              value={state}
              onChange={(event) => {
                savedFilters.setFilters({
                  state: event.target.value,
                  page: "0",
                })
              }}
            >
              <option value="">All statuses</option>
              {TASK_STATES.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </NativeSelect>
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
          skeleton="table"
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
            <Pager
              page={page}
              onPageChange={setPage}
              count={tasks.data.count}
              pageSize={50}
              noun="retained tasks"
              busy={tasks.isFetching}
            />
          </>
        )}
      </section>
      <TaskDetails
        taskId={selectedTaskId}
        live={live}
        cancelDisabled={revoke.isPending}
        onClose={() => setSelectedTaskId(null)}
        onCancel={(task) =>
          setTarget({ task_id: task.id, worker: task.worker_name })
        }
      />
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
