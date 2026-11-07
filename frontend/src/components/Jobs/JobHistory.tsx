import { useQuery } from "@tanstack/react-query"
import type { JobPublic } from "@/client"
import { jobsListJobsOptions } from "@/client/@tanstack/react-query.gen"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Button } from "@/components/ui/button"
import { formatJobDate } from "./format"

const PAGE_SIZE = 50

/** Polled job list. `page` is lifted so a new job can jump back to page 1. */
export function JobHistory({
  page,
  onPageChange,
  canCreate,
  onCreate,
  onSelectJob,
}: {
  page: number
  onPageChange: (page: number) => void
  canCreate: boolean
  onCreate: () => void
  onSelectJob: (id: string) => void
}) {
  const jobs = useQuery({
    ...jobsListJobsOptions({
      query: { skip: page * PAGE_SIZE, limit: PAGE_SIZE },
    }),
    refetchInterval: 5000,
  })
  const columns: DataTableColumn<JobPublic>[] = [
    {
      accessorKey: "id",
      header: "Job",
      cell: ({ row }) => (
        <Button variant="link" onClick={() => onSelectJob(row.original.id)}>
          {row.original.id}
        </Button>
      ),
    },
    { accessorKey: "handler", header: "Handler" },
    {
      accessorKey: "status",
      header: "Status",
      cell: ({ row }) => <StatusBadge status={row.original.status} />,
    },
    {
      id: "attempts",
      header: "Attempts",
      cell: ({ row }) =>
        `${row.original.attempts}/${row.original.max_attempts}`,
    },
    {
      accessorKey: "created_at",
      header: "Created",
      cell: ({ row }) => formatJobDate(row.original.created_at),
    },
  ]
  return (
    <>
      <Button disabled={!canCreate} onClick={onCreate}>
        New job
      </Button>
      <LiveFeedback
        updatedAt={jobs.dataUpdatedAt}
        fetching={jobs.isFetching}
        error={jobs.isError}
        interval={5}
      />
      <QueryState
        pending={jobs.isPending}
        error={jobs.isError}
        loadingMessage="Loading jobs…"
        skeleton="table"
        errorMessage="Unable to load jobs."
        onRetry={() => void jobs.refetch()}
      />
      {jobs.data && (
        <div className="overflow-x-auto">
          <DataTable
            columns={columns}
            data={jobs.data}
            manualPagination
            emptyMessage="No jobs yet."
          />
        </div>
      )}
      <Pager
        label="Job pages"
        page={page}
        onPageChange={onPageChange}
        hasNext={jobs.data?.length === PAGE_SIZE}
        busy={jobs.isFetching || jobs.isError}
      />
    </>
  )
}
