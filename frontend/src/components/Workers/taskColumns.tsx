import type { WorkerTask } from "@/client"
import type { DataTableColumn } from "@/components/Common/DataTable"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import { elapsed, formatSeconds, isCancellable } from "./tasks"

/** Columns of the task table; actions are handled by the page. */
export function taskColumns({
  onDetails,
  onCancel,
  cancelDisabled,
}: {
  onDetails: (task: WorkerTask) => void
  onCancel: (task: WorkerTask) => void
  cancelDisabled: boolean
}): DataTableColumn<WorkerTask>[] {
  return [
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
      cell: ({ row }) => formatSeconds(row.original.updated_at),
    },
    {
      accessorKey: "attempt",
      header: "Attempt",
      cell: ({ row }) => (row.original.attempt ?? 0) + 1,
    },
    {
      id: "duration",
      header: "Elapsed",
      cell: ({ row }) => elapsed(row.original),
    },
    {
      id: "details",
      header: "Details",
      cell: ({ row }) => (
        <Button variant="link" onClick={() => onDetails(row.original)}>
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
            <Progress
              value={row.original.progress}
              aria-label={`Progress for ${row.original.name}`}
              className="w-20"
            />
            <span>{row.original.progress}%</span>
          </div>
        ),
    },
    {
      id: "actions",
      header: "Actions",
      cell: ({ row }) =>
        isCancellable(row.original) && (
          <Button
            variant="outline"
            size="sm"
            disabled={row.original.cancel_requested || cancelDisabled}
            onClick={() => onCancel(row.original)}
          >
            Cancel task
          </Button>
        ),
    },
  ]
}
