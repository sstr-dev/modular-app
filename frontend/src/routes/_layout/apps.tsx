import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Plus, RefreshCw } from "lucide-react"
import { useId, useState } from "react"

import {
  type ApplicationCreate,
  type ApplicationPublic,
  AppsService,
  UsersService,
} from "@/client"
import {
  appsReadApplicationsOptions,
  appsReadApplicationsQueryKey,
  appsReadJobsOptions,
  appsReadJobsQueryKey,
  appsReadMenuQueryKey,
  usersReadUserMeQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable } from "@/components/Common/DataTable"
import { DetailPanel, LiveFeedback } from "@/components/Common/DetailPanel"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { useSavedFilters } from "@/components/Common/SavedFilters"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { Textarea } from "@/components/ui/textarea"
import useAuth, { hasPermission } from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { rbacKeys } from "@/hooks/useRbacCatalog"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

export const Route = createFileRoute("/_layout/apps")({
  staticData: { breadcrumb: "Apps" },
  component: Apps,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (
      !hasPermission(user, "apps:read") ||
      !hasPermission(user, "apps:manage")
    )
      throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Apps" }],
  }),
})

const defaults: ApplicationCreate = {
  id: "",
  name: "",
  description: "",
  category: "Apps",
  icon: "",
  is_enabled: true,
  sort_order: 0,
  url: "",
  homepage: "",
  embedded: true,
  trusted_content: false,
  frame_maximized: false,
  public_access: false,
  entrypoint: "index.html",
  install_method: "external",
  repository: "",
  asset_pattern: "*.zip",
  strip_directory: "",
  entry_pattern: "",
  check_interval: 86400,
}
const fields = [
  {
    placeholder: "e.g. Markdown Editor",
    key: "name",
    label: "Name",
    max: 100,
    required: true,
  },
  {
    placeholder: "e.g. Write and preview Markdown in your browser",
    key: "description",
    label: "Description",
    max: 2000,
  },
  {
    placeholder: "e.g. Productivity",
    key: "category",
    label: "Category",
    max: 100,
    required: true,
  },
  {
    placeholder: "e.g. file-text",
    key: "icon",
    label: "Icon identifier",
    max: 100,
  },
  {
    placeholder: "https://example.com",
    key: "homepage",
    label: "Project homepage",
    max: 2048,
    type: "url",
  },
] as const
const releaseFields = [
  {
    placeholder: "index.html",
    key: "entrypoint",
    label: "Entrypoint",
    max: 200,
  },
  {
    placeholder: "e.g. dist (leave empty to keep the archive structure)",
    key: "strip_directory",
    label: "Archive directory to strip",
    max: 200,
  },
  {
    placeholder: "e.g. */index.html (optional)",
    key: "entry_pattern",
    label: "Entrypoint pattern (optional)",
    max: 200,
  },
] as const

const isActiveJob = (job: { status: string }) =>
  job.status === "queued" || job.status === "running"

function Apps() {
  const { can, user } = useAuth()
  const allowed = can("apps:read") && can("apps:manage")
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const formId = useId()
  const remembered = useSavedFilters("apps", user?.id, { page: "0" })
  const page = Math.max(0, Number.parseInt(remembered.filters.page, 10) || 0)
  const setPage = (value: number) =>
    remembered.setFilters({ page: String(value) })
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [editor, setEditor] = useState<"create" | "edit" | null>(null)
  const [draft, setDraft] = useState<ApplicationCreate>(defaults)
  const [archive, setArchive] = useState<File | null>(null)
  const [uploadVersion, setUploadVersion] = useState(0)
  const [rollbackOpen, setRollbackOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const catalog = useQuery({
    ...appsReadApplicationsOptions({ query: { skip: page * 20, limit: 20 } }),
    enabled: allowed,
    refetchInterval: 10000,
  })
  const selected = catalog.data?.data.find((app) => app.id === selectedId)
  const jobs = useQuery({
    ...appsReadJobsOptions({
      path: { app_id: selectedId ?? "" },
      query: { skip: 0, limit: 200 },
    }),
    enabled: allowed && !!selected,
    // Poll quickly only while a job is in flight; mutations invalidate this query.
    refetchInterval: (query) =>
      query.state.data?.data.some(isActiveJob) ? 3000 : 30000,
  })
  const busy = jobs.data?.data.some(isActiveJob) ?? false
  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: allOf(appsReadApplicationsQueryKey),
      }),
      queryClient.invalidateQueries({ queryKey: allOf(appsReadMenuQueryKey) }),
      queryClient.invalidateQueries({ queryKey: allOf(appsReadJobsQueryKey) }),
    ])
  }
  const save = useMutation({
    mutationFn: async () => {
      if (editor === "edit") {
        const { id, ...body } = draft
        return (
          await AppsService.updateApplication({ path: { app_id: id }, body })
        ).data
      }
      return (await AppsService.createApplication({ body: draft })).data
    },
    onSuccess: async () => {
      setEditor(null)
      showSuccessToast("Application saved")
      await refresh()
      await invalidate(queryClient, rbacKeys.permissions)
    },
    onError: handleError.bind(showErrorToast),
  })
  const jobMutation = useMutation({
    mutationFn: async (
      operation:
        | "install"
        | "update"
        | "check"
        | "rollback"
        | "upload"
        | { dispatch: string },
    ) => {
      if (!selected) throw new Error("Select an application")
      const path = { app_id: selected.id }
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
      if (!selected) throw new Error("Select an application")
      return AppsService.deleteApplication({ path: { app_id: selected.id } })
    },
    onSuccess: async ({ data }) => {
      setDeleteOpen(false)
      setSelectedId(null)
      setPage(0)
      showSuccessToast(data.message)
      await Promise.all([
        refresh(),
        invalidate(queryClient, rbacKeys.permissions),
        queryClient.invalidateQueries({ queryKey: usersReadUserMeQueryKey() }),
      ])
    },
    onError: handleError.bind(showErrorToast),
  })
  const edit = (app?: ApplicationPublic) => {
    setDraft(
      app
        ? {
            id: app.id,
            name: app.name,
            description: app.description,
            category: app.category,
            icon: app.icon,
            is_enabled: app.is_enabled,
            sort_order: app.sort_order,
            url: app.url,
            homepage: app.homepage,
            embedded: app.embedded,
            trusted_content: app.trusted_content,
            frame_maximized: app.frame_maximized,
            public_access: app.public_access,
            entrypoint: app.entrypoint,
            install_method: app.install_method,
            repository: app.repository,
            asset_pattern: app.asset_pattern,
            strip_directory: app.strip_directory,
            entry_pattern: app.entry_pattern,
            check_interval: app.check_interval,
          }
        : { ...defaults },
    )
    setEditor(app ? "edit" : "create")
  }
  const changePage = (next: number) => {
    setPage(next)
    setSelectedId(null)
    setArchive(null)
  }
  if (!allowed)
    return (
      <p role="alert">You do not have permission to manage applications.</p>
    )
  const actionsDisabled = jobMutation.isPending || busy || !jobs.isSuccess

  return (
    <div className="space-y-4">
      <PageHeader
        title="Apps"
        description="Manage the browser-app catalog and installed releases."
        actions={
          <Button onClick={() => edit()}>
            <Plus />
            New app
          </Button>
        }
      />
      <LiveFeedback
        updatedAt={catalog.dataUpdatedAt}
        fetching={catalog.isFetching}
        error={catalog.isError}
        interval={10}
      />
      <div className="space-y-4">
        <section className="space-y-3" aria-label="Applications">
          {catalog.isPending ? (
            <p role="status">Loading applications…</p>
          ) : catalog.isError ? (
            <div role="alert" className="space-y-2">
              <p>Unable to load applications.</p>
              <Button variant="outline" onClick={() => catalog.refetch()}>
                Retry
              </Button>
            </div>
          ) : (
            <>
              {catalog.data.data.length === 0 && (
                <p className="text-muted-foreground">
                  No applications yet. Create an app to get started.
                </p>
              )}
              {catalog.data.data.map((app) => (
                <button
                  type="button"
                  key={app.id}
                  disabled={jobMutation.isPending}
                  aria-pressed={selectedId === app.id}
                  className={`w-full space-y-2 rounded-lg border p-4 text-left focus-visible:ring-2 focus-visible:ring-ring ${selectedId === app.id ? "border-primary bg-muted/50" : ""}`}
                  onClick={() => {
                    setSelectedId(app.id)
                    setArchive(null)
                    setUploadVersion((value) => value + 1)
                  }}
                >
                  <span className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold">{app.name}</span>
                    <Badge variant={app.is_enabled ? "secondary" : "outline"}>
                      {app.is_enabled ? "Enabled" : "Disabled"}
                    </Badge>
                  </span>
                  <span className="block font-mono text-xs text-muted-foreground">
                    {app.id}
                  </span>
                  <span className="block text-sm">{app.description}</span>
                  <span className="block text-xs text-muted-foreground">
                    {app.category} · {app.install_method} ·{" "}
                    {app.version || "No installed version"}
                  </span>
                </button>
              ))}
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm text-muted-foreground">
                  {catalog.data.count} apps · Page {page + 1}
                </span>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    disabled={
                      page === 0 || catalog.isFetching || jobMutation.isPending
                    }
                    onClick={() => changePage(page - 1)}
                  >
                    Previous
                  </Button>
                  <Button
                    variant="outline"
                    disabled={
                      (page + 1) * 20 >= catalog.data.count ||
                      catalog.isFetching ||
                      jobMutation.isPending
                    }
                    onClick={() => changePage(page + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </>
          )}
        </section>
        <DetailPanel
          open={!!selectedId}
          title={selected?.name ?? "Application details"}
          description="Configuration, releases and background jobs"
          onOpenChange={(open) => {
            if (
              !open &&
              !jobMutation.isPending &&
              (!archive || window.confirm("Discard the selected upload?"))
            ) {
              setSelectedId(null)
              setArchive(null)
            }
          }}
        >
          <section className="space-y-4" aria-label="Application management">
            {!selected ? (
              <p className="text-muted-foreground">
                Select an app to manage its configuration and releases.
              </p>
            ) : (
              <>
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-semibold">{selected.name}</h2>
                  <Button
                    variant="outline"
                    disabled={actionsDisabled}
                    onClick={() => edit(selected)}
                  >
                    Edit
                  </Button>
                </div>
                <dl className="grid grid-cols-2 gap-2 text-sm">
                  <dt>Current version</dt>
                  <dd>{selected.version || "—"}</dd>
                  <dt>Latest version</dt>
                  <dd>{selected.latest_version || "—"}</dd>
                  <dt>Rollback version</dt>
                  <dd>{selected.backup_version || "—"}</dd>
                  <dt>Launch permission</dt>
                  <dd className="break-all font-mono text-xs">
                    {selected.permission_key}
                  </dd>
                </dl>
                {selected.public_url && (
                  <Button asChild variant="outline">
                    <a
                      href={
                        selected.public_url.startsWith("/")
                          ? `${(import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "")}${selected.public_url}`
                          : selected.public_url
                      }
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      Open public app
                    </a>
                  </Button>
                )}
                {selected.error && (
                  <p
                    role="alert"
                    className="break-words text-sm text-destructive"
                  >
                    {selected.error}
                  </p>
                )}
                {busy && (
                  <p role="status" className="text-sm">
                    An application job is queued or running.
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  {(selected.install_method === "github_release" ||
                    selected.install_method === "github_repo_files") && (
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
                            selected.current_generation ? "update" : "install",
                          )
                        }
                      >
                        {selected.current_generation ? "Update" : "Install"}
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
                  {selected.previous_generation && (
                    <Button
                      variant="outline"
                      disabled={actionsDisabled}
                      onClick={() => setRollbackOpen(true)}
                    >
                      Roll back
                    </Button>
                  )}
                </div>
                {selected.install_method === "upload" && (
                  <div className="space-y-2">
                    <Label htmlFor={`${formId}-archive`}>ZIP archive</Label>
                    <Input
                      key={`${selected.id}-${uploadVersion}`}
                      id={`${formId}-archive`}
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
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Refresh jobs"
                    onClick={() => {
                      void refresh()
                    }}
                  >
                    <RefreshCw />
                  </Button>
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
                      columns={[
                        { accessorKey: "operation", header: "Operation" },
                        {
                          accessorKey: "status",
                          header: "Status",
                          cell: ({ row }) => (
                            <StatusBadge
                              status={row.original.status}
                              variant="secondary"
                            />
                          ),
                        },
                        {
                          accessorKey: "created_at",
                          header: "Created",
                          cell: ({ row }) =>
                            new Date(
                              row.original.created_at * 1000,
                            ).toLocaleString(),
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
                                onClick={() =>
                                  jobMutation.mutate({
                                    dispatch: row.original.id,
                                  })
                                }
                              >
                                Retry dispatch
                              </Button>
                            ),
                        },
                      ]}
                    />
                  </>
                )}
              </>
            )}
          </section>
        </DetailPanel>
      </div>
      <Dialog
        open={editor !== null}
        onOpenChange={(open) => {
          if (!open && !save.isPending) setEditor(null)
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>
              {editor === "edit" ? "Edit application" : "New application"}
            </DialogTitle>
            <DialogDescription>
              Configure catalog information and the installation source.
            </DialogDescription>
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault()
              save.mutate()
            }}
          >
            <fieldset
              disabled={save.isPending}
              className="grid gap-4 sm:grid-cols-2"
            >
              <div className="space-y-2 sm:col-span-2">
                <Label htmlFor={`${formId}-slug`}>Slug</Label>
                <Input
                  id={`${formId}-slug`}
                  placeholder="e.g. markdown-editor"
                  value={draft.id}
                  disabled={editor === "edit"}
                  required
                  maxLength={64}
                  pattern="[a-z0-9]+(-[a-z0-9]+)*"
                  onChange={(event) =>
                    setDraft({ ...draft, id: event.target.value })
                  }
                />
              </div>
              {fields.map((field) => (
                <div key={field.key} className="space-y-2">
                  <Label htmlFor={`${formId}-${field.key}`}>
                    {field.label}
                  </Label>
                  <Input
                    id={`${formId}-${field.key}`}
                    value={draft[field.key] ?? ""}
                    placeholder={field.placeholder}
                    maxLength={field.max}
                    required={"required" in field && field.required}
                    type={"type" in field ? field.type : "text"}
                    onChange={(event) =>
                      setDraft({ ...draft, [field.key]: event.target.value })
                    }
                  />
                </div>
              ))}
              <div className="space-y-2">
                <Label htmlFor={`${formId}-method`}>Installation source</Label>
                <select
                  id={`${formId}-method`}
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                  value={draft.install_method}
                  onChange={(event) =>
                    setDraft({
                      ...draft,
                      install_method: event.target
                        .value as ApplicationCreate["install_method"],
                    })
                  }
                >
                  <option value="external">External link</option>
                  <option value="upload">ZIP upload</option>
                  <option value="github_release">GitHub release</option>
                  <option value="github_repo_files">
                    GitHub repository files
                  </option>
                </select>
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${formId}-order`}>Menu order</Label>
                <Input
                  id={`${formId}-order`}
                  placeholder="e.g. 10"
                  type="number"
                  step={1}
                  required
                  value={draft.sort_order}
                  onChange={(event) =>
                    setDraft({
                      ...draft,
                      sort_order: event.target.valueAsNumber,
                    })
                  }
                />
              </div>
              {draft.install_method === "external" ? (
                <div className="space-y-2 sm:col-span-2">
                  <Label htmlFor={`${formId}-url`}>Launch URL</Label>
                  <Input
                    id={`${formId}-url`}
                    placeholder="https://app.example.com"
                    type="url"
                    required
                    maxLength={2048}
                    value={draft.url}
                    onChange={(event) =>
                      setDraft({ ...draft, url: event.target.value })
                    }
                  />
                </div>
              ) : (
                <>
                  {releaseFields.map((field) => (
                    <div key={field.key} className="space-y-2">
                      <Label htmlFor={`${formId}-${field.key}`}>
                        {field.label}
                      </Label>
                      <Input
                        id={`${formId}-${field.key}`}
                        required={field.key === "entrypoint"}
                        placeholder={field.placeholder}
                        maxLength={field.max}
                        value={draft[field.key] ?? ""}
                        onChange={(event) =>
                          setDraft({
                            ...draft,
                            [field.key]: event.target.value,
                          })
                        }
                      />
                    </div>
                  ))}
                  {(draft.install_method === "github_release" ||
                    draft.install_method === "github_repo_files") && (
                    <>
                      <div className="space-y-2">
                        <Label htmlFor={`${formId}-repo`}>
                          GitHub owner/repository
                        </Label>
                        <Input
                          id={`${formId}-repo`}
                          placeholder="e.g. owner/browser-app"
                          required
                          maxLength={200}
                          pattern="[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+"
                          value={draft.repository}
                          onChange={(event) =>
                            setDraft({
                              ...draft,
                              repository: event.target.value,
                            })
                          }
                        />
                      </div>
                      <div className="space-y-2">
                        <Label htmlFor={`${formId}-asset`}>
                          {draft.install_method === "github_repo_files"
                            ? "Repository files (one path per line)"
                            : "ZIP asset pattern"}
                        </Label>
                        {draft.install_method === "github_repo_files" ? (
                          <Textarea
                            id={`${formId}-asset`}
                            placeholder="index.html"
                            required
                            maxLength={200}
                            value={draft.asset_pattern}
                            onChange={(event) =>
                              setDraft({
                                ...draft,
                                asset_pattern: event.target.value,
                              })
                            }
                          />
                        ) : (
                          <Input
                            id={`${formId}-asset`}
                            placeholder="e.g. browser-app-*.zip"
                            maxLength={200}
                            value={draft.asset_pattern}
                            onChange={(event) =>
                              setDraft({
                                ...draft,
                                asset_pattern: event.target.value,
                              })
                            }
                          />
                        )}
                      </div>
                      <div className="space-y-2">
                        <Label htmlFor={`${formId}-interval`}>
                          Check interval (seconds)
                        </Label>
                        <Input
                          id={`${formId}-interval`}
                          placeholder="86400 (24 hours)"
                          type="number"
                          min={1}
                          required
                          value={draft.check_interval}
                          onChange={(event) =>
                            setDraft({
                              ...draft,
                              check_interval: event.target.valueAsNumber,
                            })
                          }
                        />
                      </div>
                    </>
                  )}
                </>
              )}
              <label
                htmlFor={`${formId}-enabled`}
                className="flex items-center gap-2"
              >
                <Checkbox
                  id={`${formId}-enabled`}
                  checked={draft.is_enabled}
                  onCheckedChange={(value) =>
                    setDraft({ ...draft, is_enabled: value === true })
                  }
                />
                Enabled
              </label>
              <label
                htmlFor={`${formId}-embedded`}
                className="flex items-center gap-2"
              >
                <Checkbox
                  id={`${formId}-embedded`}
                  checked={draft.embedded}
                  onCheckedChange={(value) =>
                    setDraft({ ...draft, embedded: value === true })
                  }
                />
                Open embedded
              </label>
              <div className="space-y-2">
                <label
                  htmlFor={`${formId}-public`}
                  className="flex items-center gap-2"
                >
                  <Checkbox
                    id={`${formId}-public`}
                    checked={draft.public_access}
                    onCheckedChange={(value) =>
                      setDraft({ ...draft, public_access: value === true })
                    }
                    aria-describedby={`${formId}-public-description`}
                  />
                  Public access
                </label>
                <p
                  id={`${formId}-public-description`}
                  className="text-sm text-muted-foreground"
                >
                  Anyone with the direct link can open installed app files
                  without signing in or launch permissions. No session or
                  automatic renewal is used. External sites keep their own
                  authentication.
                </p>
              </div>
              <label
                htmlFor={`${formId}-maximized`}
                className="flex items-center gap-2"
              >
                <Checkbox
                  id={`${formId}-maximized`}
                  checked={draft.frame_maximized}
                  onCheckedChange={(value) =>
                    setDraft({ ...draft, frame_maximized: value === true })
                  }
                />
                Fill available frame space
              </label>
              <div className="space-y-2">
                <label
                  htmlFor={`${formId}-trusted`}
                  className="flex items-center gap-2"
                >
                  <Checkbox
                    id={`${formId}-trusted`}
                    checked={draft.trusted_content}
                    onCheckedChange={(value) =>
                      setDraft({ ...draft, trusted_content: value === true })
                    }
                    aria-describedby={`${formId}-trusted-description`}
                  />
                  Trusted app content
                </label>
                <p
                  id={`${formId}-trusted-description`}
                  className="text-sm text-muted-foreground"
                >
                  Allows browser storage and Serial/USB access. Only enable for
                  apps you trust: apps sharing the main frontend's origin can
                  access its storage, including login tokens.
                </p>
              </div>
            </fieldset>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={save.isPending}
                onClick={() => setEditor(null)}
              >
                Cancel
              </Button>
              <LoadingButton type="submit" loading={save.isPending}>
                Save application
              </LoadingButton>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={rollbackOpen}
        onOpenChange={setRollbackOpen}
        title="Roll back application?"
        description={
          <>
            Switch {selected?.name} to version{" "}
            {selected?.backup_version || "previous"}.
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
            Delete {selected?.name}, its installed releases, job records and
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
    </div>
  )
}
