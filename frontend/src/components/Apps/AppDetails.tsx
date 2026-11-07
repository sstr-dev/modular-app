import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { RefreshCw } from "lucide-react"
import { useId, useState } from "react"
import {
  type ApplicationJobPublic,
  type ApplicationPublic,
  AppsService,
} from "@/client"
import {
  appsReadJobsOptions,
  usersReadUserMeQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { DetailPanel, LiveFeedback } from "@/components/Common/DetailPanel"
import { IconButton } from "@/components/Common/IconButton"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { rbacKeys } from "@/hooks/useRbacCatalog"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { appKeys } from "./queryKeys"
import { isGitHub } from "./schema"

type JobOperation =
  | "install"
  | "update"
  | "check"
  | "rollback"
  | "upload"
  | { dispatch: string }

const isActiveJob = (job: { status: string }) =>
  job.status === "queued" || job.status === "running"

const publicHref = (url: string) =>
  url.startsWith("/")
    ? `${(import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "")}${url}`
    : url

/**
 * Side panel for one application: versions, release actions, uploads and jobs.
 * Keyed by app id in the parent, so upload state resets when switching apps.
 */
export function AppDetails({
  app,
  open,
  onClose,
  onEdit,
  onDeleted,
}: {
  /** Undefined while the selected app is not on the current catalog page. */
  app?: ApplicationPublic
  open: boolean
  onClose: () => void
  onEdit: (app: ApplicationPublic) => void
  onDeleted: () => void
}) {
  const queryClient = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const archiveId = useId()
  const [archive, setArchive] = useState<File | null>(null)
  const [uploadVersion, setUploadVersion] = useState(0)
  const [rollbackOpen, setRollbackOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const jobs = useQuery({
    ...appsReadJobsOptions({
      path: { app_id: app?.id ?? "" },
      query: { skip: 0, limit: 200 },
    }),
    enabled: !!app,
    // Poll quickly only while a job is in flight; mutations invalidate this query.
    refetchInterval: (query) =>
      query.state.data?.data.some(isActiveJob) ? 3000 : 30000,
  })
  const busy = jobs.data?.data.some(isActiveJob) ?? false
  const refresh = () => invalidate(queryClient, appKeys)
  const jobMutation = useMutation({
    mutationFn: async (operation: JobOperation) => {
      if (!app) throw new Error("Select an application")
      const path = { app_id: app.id }
      if (typeof operation !== "string")
        return AppsService.dispatchJob({
          path: { ...path, job_id: operation.dispatch },
        })
      if (operation === "upload") {
        if (!archive) throw new Error("Select a ZIP archive")
        return AppsService.uploadApplication({ path, body: { archive } })
      }
      return AppsService.createJob({ path, body: { operation } })
    },
    onSuccess: () => {
      setRollbackOpen(false)
      setArchive(null)
      setUploadVersion((value) => value + 1)
      showSuccessToast("Application job queued")
    },
    onError: handleError.bind(showErrorToast),
    // A broker error can still leave a durable queued job; always reload its state.
    onSettled: refresh,
  })
  const remove = useMutation({
    mutationFn: async () => {
      if (!app) throw new Error("Select an application")
      return AppsService.deleteApplication({ path: { app_id: app.id } })
    },
    onSuccess: async ({ data }) => {
      setDeleteOpen(false)
      showSuccessToast(data.message)
      onDeleted()
      await Promise.all([
        refresh(),
        invalidate(queryClient, rbacKeys.permissions),
        queryClient.invalidateQueries({ queryKey: usersReadUserMeQueryKey() }),
      ])
    },
    onError: handleError.bind(showErrorToast),
  })
  const actionsDisabled = jobMutation.isPending || busy || !jobs.isSuccess
  const columns: DataTableColumn<ApplicationJobPublic>[] = [
    { accessorKey: "operation", header: "Operation" },
    {
      accessorKey: "status",
      header: "Status",
      cell: ({ row }) => <StatusBadge status={row.original.status} />,
    },
    {
      accessorKey: "created_at",
      header: "Created",
      cell: ({ row }) =>
        new Date(row.original.created_at * 1000).toLocaleString(),
    },
    {
      accessorKey: "error",
      header: "Error",
      cell: ({ row }) => (
        <span className="whitespace-normal break-words text-destructive">
          {row.original.error || "—"}
        </span>
      ),
    },
    {
      id: "actions",
      header: "Actions",
      cell: ({ row }) =>
        row.original.status === "queued" && (
          <Button
            size="sm"
            variant="outline"
            disabled={jobMutation.isPending}
            onClick={() => jobMutation.mutate({ dispatch: row.original.id })}
          >
            Retry dispatch
          </Button>
        ),
    },
  ]

  return (
    <DetailPanel
      open={open}
      title={app?.name ?? "Application details"}
      description="Configuration, releases and background jobs"
      onOpenChange={async (next) => {
        if (
          !next &&
          !jobMutation.isPending &&
          (!archive ||
            (await confirm({
              title: "Discard the selected upload?",
              confirmLabel: "Discard",
              destructive: true,
            })))
        ) {
          // The same instance is reused if this app is reopened.
          setArchive(null)
          setUploadVersion((value) => value + 1)
          onClose()
        }
      }}
    >
      <section className="space-y-4" aria-label="Application management">
        {!app ? (
          <p className="text-muted-foreground">
            Select an app to manage its configuration and releases.
          </p>
        ) : (
          <>
            <div className="flex items-center justify-between gap-3">
              <h2 className="font-semibold">{app.name}</h2>
              <Button
                variant="outline"
                disabled={actionsDisabled}
                onClick={() => onEdit(app)}
              >
                Edit
              </Button>
            </div>
            <dl className="grid grid-cols-2 gap-2 text-sm">
              <dt>Current version</dt>
              <dd>{app.version || "—"}</dd>
              <dt>Latest version</dt>
              <dd>{app.latest_version || "—"}</dd>
              <dt>Rollback version</dt>
              <dd>{app.backup_version || "—"}</dd>
              <dt>Launch permission</dt>
              <dd className="break-all font-mono text-xs">
                {app.permission_key}
              </dd>
            </dl>
            {app.public_url && (
              <Button asChild variant="outline">
                <a
                  href={publicHref(app.public_url)}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Open public app
                </a>
              </Button>
            )}
            {app.error && (
              <ErrorNotice className="break-words">{app.error}</ErrorNotice>
            )}
            {busy && (
              <p role="status" className="text-sm">
                An application job is queued or running.
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              {isGitHub(app.install_method) && (
                <>
                  <Button
                    disabled={actionsDisabled}
                    onClick={() => jobMutation.mutate("check")}
                  >
                    Check version
                  </Button>
                  <Button
                    disabled={actionsDisabled}
                    onClick={() =>
                      jobMutation.mutate(
                        app.current_generation ? "update" : "install",
                      )
                    }
                  >
                    {app.current_generation ? "Update" : "Install"}
                  </Button>
                </>
              )}
              <Button
                variant="destructive"
                disabled={actionsDisabled || remove.isPending}
                onClick={() => setDeleteOpen(true)}
              >
                Delete app
              </Button>
              {app.previous_generation && (
                <Button
                  variant="outline"
                  disabled={actionsDisabled}
                  onClick={() => setRollbackOpen(true)}
                >
                  Roll back
                </Button>
              )}
            </div>
            {app.install_method === "upload" && (
              <div className="space-y-2">
                <Label htmlFor={archiveId}>ZIP archive</Label>
                <Input
                  key={uploadVersion}
                  id={archiveId}
                  type="file"
                  accept=".zip,application/zip"
                  disabled={actionsDisabled}
                  onChange={(event) =>
                    setArchive(event.target.files?.[0] ?? null)
                  }
                />
                <LoadingButton
                  loading={jobMutation.isPending}
                  disabled={actionsDisabled || !archive}
                  onClick={() => jobMutation.mutate("upload")}
                >
                  Upload and install
                </LoadingButton>
              </div>
            )}
            <div className="flex items-center justify-between">
              <h3 className="font-medium">Jobs</h3>
              <IconButton label="Refresh jobs" onClick={() => void refresh()}>
                <RefreshCw />
              </IconButton>
            </div>
            <LiveFeedback
              updatedAt={jobs.dataUpdatedAt}
              fetching={jobs.isFetching}
              error={jobs.isError}
              interval={3}
            />
            <p role="status" aria-live="polite" className="text-sm">
              {jobs.data?.data[0]
                ? `Latest job: ${jobs.data.data[0].operation} · ${jobs.data.data[0].status}`
                : ""}
            </p>
            <QueryState
              pending={jobs.isPending}
              error={jobs.isError}
              loadingMessage="Loading jobs…"
              skeleton="table"
              errorMessage="Unable to load jobs. Use Refresh to retry."
            />
            {jobs.isSuccess && (
              <>
                {jobs.data.count > jobs.data.data.length && (
                  <p className="text-sm text-muted-foreground">
                    Showing the latest {jobs.data.data.length} of{" "}
                    {jobs.data.count} jobs.
                  </p>
                )}
                <DataTable
                  data={jobs.data.data}
                  emptyMessage="No jobs yet."
                  columns={columns}
                />
              </>
            )}
          </>
        )}
      </section>
      <ConfirmDialog
        open={rollbackOpen}
        onOpenChange={setRollbackOpen}
        title="Roll back application?"
        description={
          <>
            Switch {app?.name} to version {app?.backup_version || "previous"}.
          </>
        }
        confirmLabel="Roll back"
        pending={jobMutation.isPending}
        onConfirm={() => jobMutation.mutate("rollback")}
      />
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title="Delete application?"
        description={
          <>
            Delete {app?.name}, its installed releases, job records and
            individual launch permission assignments. Audit entries remain. This
            cannot be undone.
          </>
        }
        confirmLabel="Delete application"
        cancelLabel="Keep app"
        pending={remove.isPending}
        destructive
        onConfirm={() => remove.mutate()}
      />
    </DetailPanel>
  )
}
