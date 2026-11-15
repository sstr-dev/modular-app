import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pause, Pencil, Play, Trash2 } from "lucide-react"
import { useState } from "react"
import { JobsService, type SchedulePublic } from "@/client"
import {
  jobsListSchedulesOptions,
  jobsListSchedulesQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { JobEditor } from "@/components/Jobs/JobEditor"
import { Button } from "@/components/ui/button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf } from "@/lib/queryKeys"
import { handleError } from "@/utils"

export function Schedules({
  handlers,
  onSelectJob,
}: {
  handlers: string[]
  onSelectJob: (id: string) => void
}) {
  const { user } = useAuth()
  const cache = useQueryClient()
  const [page, setPage] = useState(0)
  const [editing, setEditing] = useState<SchedulePublic | "new" | null>(null)
  const [deleting, setDeleting] = useState<SchedulePublic | null>(null)
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const refresh = () =>
    cache.invalidateQueries({ queryKey: allOf(jobsListSchedulesQueryKey) })
  const query = useQuery({
    ...jobsListSchedulesOptions({ query: { skip: page * 50, limit: 50 } }),
    enabled: !!user?.is_superuser,
    refetchInterval: 30000,
  })
  const remove = useMutation({
    mutationFn: (id: string) =>
      JobsService.deleteSchedule({ path: { schedule_id: id } }),
    onSuccess: async () => {
      setDeleting(null)
      setPage(0)
      showSuccessToast("Schedule deleted")
      await refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const toggle = useMutation({
    mutationFn: (schedule: SchedulePublic) => {
      const { id, last_job_id: _last, ...body } = schedule
      return JobsService.updateSchedule({
        path: { schedule_id: id },
        body: { ...body, enabled: !schedule.enabled },
      })
    },
    onSuccess: async () => {
      showSuccessToast("Schedule updated")
      await refresh()
    },
    onError: (error: Error) => {
      handleError.call(showErrorToast, error)
      void refresh()
    },
  })
  const columns: DataTableColumn<SchedulePublic>[] = [
    { accessorKey: "name", header: "Name" },
    { accessorKey: "handler", header: "Handler" },
    {
      id: "interval",
      header: "Interval",
      cell: ({ row }) => `${row.original.interval_seconds} seconds`,
    },
    {
      id: "next",
      header: "Next run",
      cell: ({ row }) =>
        row.original.enabled
          ? new Date(row.original.next_run_at * 1000).toLocaleString()
          : "—",
    },
    {
      id: "status",
      header: "Status",
      cell: ({ row }) => (
        <StatusBadge status={row.original.enabled ? "enabled" : "paused"} />
      ),
    },
    {
      id: "last",
      header: "Last job",
      cell: ({ row }) =>
        row.original.last_job_id ? (
          <Button
            variant="link"
            onClick={() => onSelectJob(row.original.last_job_id!)}
          >
            View job
          </Button>
        ) : (
          "—"
        ),
    },
    {
      id: "actions",
      header: () => <span className="sr-only">Actions</span>,
      cell: ({ row }) => (
        <div className="flex justify-end">
          <RowActionsMenu
            label={`Actions for schedule ${row.original.name}`}
            actions={[
              {
                label: "Edit",
                icon: <Pencil />,
                onSelect: () => setEditing(row.original),
              },
              {
                label: row.original.enabled ? "Pause" : "Resume",
                icon: row.original.enabled ? <Pause /> : <Play />,
                disabled: toggle.isPending,
                onSelect: () => toggle.mutate(row.original),
              },
              {
                label: "Delete",
                icon: <Trash2 />,
                destructive: true,
                onSelect: () => setDeleting(row.original),
              },
            ]}
          />
        </div>
      ),
    },
  ]
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Recurring jobs run while the scheduler and a worker are online. Pausing
        affects future runs; existing jobs continue.
      </p>
      <div className="flex gap-2">
        <Button disabled={!handlers.length} onClick={() => setEditing("new")}>
          New schedule
        </Button>
        <Button variant="outline" onClick={() => void refresh()}>
          Refresh schedules
        </Button>
      </div>
      <LiveFeedback
        updatedAt={query.dataUpdatedAt}
        fetching={query.isFetching}
        error={query.isError}
        interval={30}
      />
      <QueryState
        pending={query.isPending}
        error={query.isError}
        loadingMessage="Loading schedules…"
        skeleton="table"
        errorMessage="Unable to load schedules."
        onRetry={() => void query.refetch()}
      />
      {query.data && (
        <div className="overflow-x-auto">
          <DataTable
            data={query.data}
            columns={columns}
            manualPagination
            emptyMessage="No schedules yet."
          />
        </div>
      )}
      <Pager
        label="Schedule pages"
        page={page}
        onPageChange={setPage}
        hasNext={query.data?.length === 50}
        busy={query.isFetching}
      />
      {editing && (
        <JobEditor
          mode="schedule"
          schedule={editing === "new" ? undefined : editing}
          handlers={handlers}
          events={[]}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            void refresh()
          }}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => {
          if (!open) setDeleting(null)
        }}
        title="Delete schedule"
        description={`Delete “${deleting?.name}”? Existing jobs remain available.`}
        confirmLabel="Delete schedule"
        destructive
        pending={remove.isPending}
        onConfirm={() => {
          if (deleting) remove.mutate(deleting.id)
        }}
      />
    </div>
  )
}
