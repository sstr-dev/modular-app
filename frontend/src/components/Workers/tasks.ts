import type { WorkerTask } from "@/client"

export const TASK_STATES: WorkerTask["state"][] = [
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

/** Worker timestamps are Unix seconds. */
export const formatSeconds = (value: number) =>
  new Date(value * 1000).toLocaleString()

/** Waiting tasks can be revoked; of running ones only app jobs stop safely. */
export const isCancellable = (task: Pick<WorkerTask, "state" | "name">) =>
  ["queued", "reserved", "scheduled", "retrying"].includes(task.state) ||
  (task.state === "active" && task.name === "app.apps.run_job")

/** Run time so far, or until it finished (unknown tasks: last update). */
export function elapsed(task: WorkerTask) {
  if (!task.started_at) return "—"
  const end =
    task.finished_at ??
    (task.state === "unknown" ? task.updated_at : Date.now() / 1000)
  return `${Math.max(0, Math.round(end - task.started_at))} s`
}
