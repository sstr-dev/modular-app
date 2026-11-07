import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { useState } from "react"
import {
  type JobPublic,
  JobsService,
  type RulePublic,
  UsersService,
} from "@/client"
import {
  jobsListHandlersQueryKey,
  jobsListJobsOptions,
  jobsListRulesOptions,
  jobsReadJobOptions,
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
import { StatusBadge } from "@/components/Common/StatusBadge"
import { JobEditor } from "@/components/Jobs/JobEditor"
import { jobKeys } from "@/components/Jobs/queryKeys"
import { Schedules } from "@/components/Jobs/Schedules"
import { Button } from "@/components/ui/button"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

export const Route = createFileRoute("/_layout/jobs")({
  component: Jobs,
  staticData: { breadcrumb: "Jobs" },
  beforeLoad: async () => {
    const { data } = await UsersService.readUserMe()
    if (!data.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Jobs" }],
  }),
})
const formatJobDate = (at: number | null) =>
  at === null ? "—" : new Date(at * 1000).toLocaleString()
const isJobPending = (job: JobPublic) =>
  ["queued", "retrying"].includes(job.status)

function Jobs() {
  const { user } = useAuth()
  const allowed = !!user?.is_superuser
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const [rulePage, setRulePage] = useState(0)
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null)
  const [editor, setEditor] = useState<{
    mode: "job" | "rule"
    rule?: RulePublic
  } | null>(null)
  const [deleting, setDeleting] = useState<RulePublic | null>(null)
  const refresh = () => invalidate(cache, jobKeys)
  const jobs = useQuery({
    ...jobsListJobsOptions({ query: { skip: page * 50, limit: 50 } }),
    enabled: allowed,
    refetchInterval: 5000,
  })
  const rules = useQuery({
    ...jobsListRulesOptions({ query: { skip: rulePage * 50, limit: 50 } }),
    enabled: allowed,
  })
  const choices = useQuery({
    // Handlers and events together; invalidated with the handler list.
    queryKey: [...jobsListHandlersQueryKey(), "with-events"],
    queryFn: async ({ signal }) => {
      const [handlers, events] = await Promise.all([
        JobsService.listHandlers({ signal }),
        JobsService.listEvents({ signal }),
      ])
      return { handlers: handlers.data, events: events.data }
    },
    enabled: allowed,
  })
  const detail = useQuery({
    ...jobsReadJobOptions({ path: { job_id: selectedJobId ?? "" } }),
    enabled: allowed && !!selectedJobId,
    refetchInterval: 3000,
  })
  const dispatch = useMutation({
    mutationFn: (id: string) =>
      JobsService.dispatchJob({ path: { job_id: id } }),
    onSuccess: async ({ data }) => {
      if (data.error) showErrorToast(data.error)
      else showSuccessToast("Dispatch requested")
      await refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const remove = useMutation({
    mutationFn: (id: string) =>
      JobsService.deleteRule({ path: { rule_id: id } }),
    onSuccess: async () => {
      setDeleting(null)
      setRulePage(0)
      showSuccessToast("Rule deleted")
      await refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const columns: DataTableColumn<JobPublic>[] = [
    {
      accessorKey: "id",
      header: "Job",
      cell: ({ row }) => (
        <Button
          variant="link"
          onClick={() => setSelectedJobId(row.original.id)}
        >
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
  const ruleColumns: DataTableColumn<RulePublic>[] = [
    { accessorKey: "name", header: "Name" },
    { accessorKey: "event", header: "Event" },
    { accessorKey: "handler", header: "Handler" },
    {
      accessorKey: "enabled",
      header: "Status",
      cell: ({ row }) => (
        <StatusBadge status={row.original.enabled ? "enabled" : "disabled"} />
      ),
    },
    {
      id: "actions",
      header: "Actions",
      cell: ({ row }) => (
        <div className="flex gap-2">
          <Button
            variant="outline"
            onClick={() => setEditor({ mode: "rule", rule: row.original })}
          >
            Edit
          </Button>
          <Button
            variant="destructive"
            onClick={() => setDeleting(row.original)}
          >
            Delete
          </Button>
        </div>
      ),
    },
  ]
  if (!allowed) return <p role="alert">Only superusers can manage jobs.</p>
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Jobs"
        description="Follow background jobs and manage event-triggered integrations."
        actions={
          <Button variant="outline" onClick={() => void refresh()}>
            Refresh
          </Button>
        }
      />
      <QueryState
        pending={choices.isPending}
        error={choices.isError}
        loadingMessage="Loading handlers…"
        errorMessage="Unable to load handlers and events."
        onRetry={() => void choices.refetch()}
      />
      <Tabs defaultValue="history">
        <TabsList>
          <TabsTrigger value="history">Job history</TabsTrigger>
          <TabsTrigger value="rules">Event rules</TabsTrigger>
          <TabsTrigger value="schedules">Schedules</TabsTrigger>
        </TabsList>
        <TabsContent value="history" className="space-y-4">
          <Button
            disabled={!choices.data?.handlers.length}
            onClick={() => setEditor({ mode: "job" })}
          >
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
          <Pagination
            page={page}
            setPage={setPage}
            hasNext={jobs.data?.length === 50}
            busy={jobs.isFetching || jobs.isError}
          />
        </TabsContent>
        <TabsContent value="rules" className="space-y-4">
          <Button
            disabled={
              !choices.data?.events.length || !choices.data?.handlers.length
            }
            onClick={() => setEditor({ mode: "rule" })}
          >
            New event rule
          </Button>
          <QueryState
            pending={rules.isPending}
            error={rules.isError}
            loadingMessage="Loading rules…"
            errorMessage="Unable to load event rules."
            onRetry={() => void rules.refetch()}
          />
          {rules.data && (
            <div className="overflow-x-auto">
              <DataTable
                columns={ruleColumns}
                data={rules.data}
                manualPagination
                emptyMessage="No event rules yet."
              />
            </div>
          )}
          <Pagination
            page={rulePage}
            setPage={setRulePage}
            hasNext={rules.data?.length === 50}
            busy={rules.isFetching || rules.isError}
          />
        </TabsContent>
        <TabsContent value="schedules">
          <Schedules
            handlers={choices.data?.handlers ?? []}
            onSelectJob={setSelectedJobId}
          />
        </TabsContent>
      </Tabs>
      <DetailPanel
        open={!!selectedJobId}
        onOpenChange={(open) => {
          if (!open) setSelectedJobId(null)
        }}
        title="Job details"
        description={selectedJobId ?? "Job status and attempts"}
      >
        <QueryState
          pending={detail.isPending}
          error={detail.isError}
          loadingMessage="Loading job…"
          errorMessage="Unable to load job details."
          onRetry={() => void detail.refetch()}
        />
        {detail.data && (
          <>
            <LiveFeedback
              updatedAt={detail.dataUpdatedAt}
              fetching={detail.isFetching}
              error={detail.isError}
              interval={3}
            />
            <StatusBadge status={detail.data.status} />
            <dl className="grid grid-cols-2 gap-3 break-words">
              <dt>Handler</dt>
              <dd>{detail.data.handler}</dd>
              <dt>Actor</dt>
              <dd>{detail.data.actor ?? "—"}</dd>
              <dt>Attempts</dt>
              <dd>
                {detail.data.attempts}/{detail.data.max_attempts}
              </dd>
              <dt>Created</dt>
              <dd>{formatJobDate(detail.data.created_at)}</dd>
              <dt>Started</dt>
              <dd>{formatJobDate(detail.data.started_at)}</dd>
              <dt>Finished</dt>
              <dd>{formatJobDate(detail.data.finished_at)}</dd>
            </dl>
            {detail.data.result && (
              <>
                <h3 className="font-medium">Result</h3>
                <pre className="overflow-auto rounded border p-3 text-sm">
                  {JSON.stringify(detail.data.result, null, 2)}
                </pre>
              </>
            )}
            {detail.data.schedule_id && (
              <p className="text-sm break-all">
                Schedule: {detail.data.schedule_id}
              </p>
            )}
            {detail.data.retry_at && (
              <RetryCountdown at={detail.data.retry_at} />
            )}
            {detail.data.error && (
              <p role="alert" className="text-destructive">
                {detail.data.error}
              </p>
            )}
            {isJobPending(detail.data) && (
              <Button
                disabled={dispatch.isPending || detail.isError}
                onClick={() => dispatch.mutate(detail.data.id)}
              >
                Redispatch job
              </Button>
            )}
          </>
        )}
      </DetailPanel>
      {editor && (
        <JobEditor
          {...editor}
          handlers={choices.data?.handlers ?? []}
          events={choices.data?.events ?? []}
          onClose={() => setEditor(null)}
          onSaved={(id) => {
            setEditor(null)
            if (id) {
              setPage(0)
              setSelectedJobId(id)
            }
            void refresh()
          }}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => {
          if (!open) setDeleting(null)
        }}
        title="Delete event rule"
        description={`Delete “${deleting?.name}”? Existing jobs will remain available.`}
        confirmLabel="Delete rule"
        destructive
        pending={remove.isPending}
        onConfirm={() => {
          if (deleting) remove.mutate(deleting.id)
        }}
      />
    </div>
  )
}

function Pagination({
  page,
  setPage,
  hasNext,
  busy,
}: {
  page: number
  setPage: (page: number) => void
  hasNext: boolean
  busy: boolean
}) {
  return (
    <nav
      aria-label="Pagination"
      className="flex items-center justify-end gap-3"
    >
      <Button
        variant="outline"
        disabled={page === 0 || busy}
        onClick={() => setPage(page - 1)}
      >
        Previous
      </Button>
      <span>Page {page + 1}</span>
      <Button
        variant="outline"
        disabled={!hasNext || busy}
        onClick={() => setPage(page + 1)}
      >
        Next
      </Button>
    </nav>
  )
}
