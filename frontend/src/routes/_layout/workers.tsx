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
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { LoadingButton } from "@/components/ui/loading-button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import useWorkerEvents from "@/hooks/useWorkerEvents"
import { handleError } from "@/utils"

export const Route = createFileRoute("/_layout/workers")({
  staticData: { breadcrumb: "Workers" },
  component: Workers,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: `Workers - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` }],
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
  const [page, setPage] = useState(0)
  const [state, setState] = useState<WorkerTask["state"] | "">("")
  const allowed = !!user?.is_superuser
  const snapshot = useQuery({
    queryKey: ["workers"],
    queryFn: async () => (await WorkersService.readWorkers()).data,
    enabled: allowed,
    refetchInterval: 15000,
    retry: false,
  })
  const tasks = useQuery({
    queryKey: ["worker_tasks", page, state],
    queryFn: async () =>
      (
        await WorkersService.readTasks({
          query: { skip: page * 50, limit: 50, ...(state ? { state } : {}) },
        })
      ).data,
    enabled: allowed,
    refetchInterval: 15000,
    retry: false,
  })
  const live = useWorkerEvents(snapshot.data?.events_url, allowed)
  const refresh = async () => {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["workers"] }),
      client.invalidateQueries({ queryKey: ["worker_tasks"] }),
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
        client.invalidateQueries({ queryKey: ["app_jobs"] }),
        client.invalidateQueries({ queryKey: ["apps"] }),
      ])
    },
  })
  if (!allowed) return <p role="alert">Superuser access required.</p>

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 data-page-title className="text-xl font-semibold">
            Workers
          </h1>
          <p data-page-description className="text-sm text-muted-foreground">
            Worker presence, current tasks and temporary task status.
          </p>
        </div>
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
      </div>
      <p className="text-sm text-muted-foreground">
        Live updates with a 15-second polling fallback. Offline means the worker
        lease expired or the worker stopped; it does not prove that its tasks
        failed.
      </p>
      {snapshot.isPending && <p role="status">Loading worker registry…</p>}
      {snapshot.isError && (
        <p role="alert" className="text-sm text-destructive">
          Worker registry unavailable. Displayed data may be outdated.
        </p>
      )}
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
                setState(event.target.value as typeof state)
                setPage(0)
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
        {tasks.isPending && <p role="status">Loading tasks…</p>}
        {tasks.isError && (
          <p role="alert" className="text-sm text-destructive">
            Task tracking unavailable. Displayed data may be outdated.
          </p>
        )}
        {tasks.data && (
          <>
            <p className="text-sm text-muted-foreground">
              Temporary metadata in Redis/Valkey, expiring after{" "}
              {Math.round(tasks.data.retention_seconds / 3600)} hours without
              updates. No arguments, results or SQL history. Unknown tasks lost
              their worker lease.
            </p>
            {tasks.data.data.length === 0 && (
              <p className="rounded-md border p-4 text-sm text-muted-foreground">
                No tasks in this view.
              </p>
            )}
            {tasks.data.data.map((task) => (
              <div key={task.id} className="space-y-2 rounded-lg border p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <h3 className="break-all font-medium">{task.name}</h3>
                    <Badge
                      variant={
                        task.state === "failed" ? "destructive" : "outline"
                      }
                    >
                      {task.state}
                    </Badge>
                    {task.cancel_requested && (
                      <Badge variant="outline">Cancellation requested</Badge>
                    )}
                  </div>
                  {(["queued", "reserved", "scheduled", "retrying"].includes(
                    task.state,
                  ) ||
                    (task.state === "active" &&
                      task.name === "app.apps.run_job")) && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={
                        task.cancel_requested ||
                        revoke.isPending ||
                        tasks.isError
                      }
                      onClick={() =>
                        setTarget({
                          task_id: task.id,
                          worker: task.worker_name,
                        })
                      }
                    >
                      Cancel task
                    </Button>
                  )}
                </div>
                <p className="break-all font-mono text-xs text-muted-foreground">
                  {task.id}
                </p>
                <p className="text-sm text-muted-foreground">
                  Worker: {task.worker_name || "Not assigned"} · Updated:{" "}
                  {date(task.updated_at)} · Attempt {(task.attempt ?? 0) + 1}
                </p>
                {task.eta && (
                  <p className="text-sm text-muted-foreground">
                    Scheduled for: {new Date(task.eta).toLocaleString()}
                  </p>
                )}
                {task.progress != null && (
                  <div className="flex items-center gap-3">
                    <progress
                      className="h-2 w-full"
                      max={100}
                      value={task.progress}
                      aria-label={`Progress for ${task.name}`}
                    />
                    <span className="text-xs">{task.progress}%</span>
                  </div>
                )}
              </div>
            ))}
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
      <Dialog
        open={target !== null}
        onOpenChange={(open) => {
          if (!open && !revoke.isPending) setTarget(null)
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Cancel task?</DialogTitle>
            <DialogDescription>
              Request cancellation of {target?.task_id}. Running application
              jobs stop at the next safe checkpoint. Work already completing may
              still succeed; no worker process is terminated.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              disabled={revoke.isPending}
              onClick={() => setTarget(null)}
            >
              Keep task
            </Button>
            <LoadingButton
              variant="destructive"
              loading={revoke.isPending}
              onClick={() => {
                if (target) revoke.mutate(target)
              }}
            >
              Cancel task
            </LoadingButton>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
