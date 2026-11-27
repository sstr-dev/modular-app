import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { ArrowLeft, Pencil, Plus, Send, Trash2 } from "lucide-react"
import { useState } from "react"
import { type PartPublic, ProductionService } from "@/client"
import { productionGetProjectOptions } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { IconButton } from "@/components/Common/IconButton"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { formatMoney } from "@/components/Printers/Costs/format"
import {
  projectStatuses,
  projectVariant,
  refreshProduction,
} from "@/components/Production/common"
import {
  DispatchList,
  DispatchPartDialog,
} from "@/components/Production/Dispatches"
import { PartDialog } from "@/components/Production/PartDialog"
import { ProjectDialog } from "@/components/Production/ProjectDialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

export const Route = createFileRoute("/_layout/projects_/$projectId")({
  staticData: {
    breadcrumb: <ProjectBreadcrumb />,
    breadcrumbParent: { label: "Projects", to: "/projects" },
  },
  component: ProjectPage,
  head: () => ({ meta: [{ title: "Project" }] }),
})

/** The project's name (from the page's query) instead of "Project". */
function ProjectBreadcrumb() {
  const { projectId } = Route.useParams()
  const project = useQuery(
    productionGetProjectOptions({ path: { project_id: projectId } }),
  )
  return <>{project.data?.name ?? "Project"}</>
}

function ProjectPage() {
  const { projectId } = Route.useParams()
  const { can } = useAuth()
  const cache = useQueryClient()
  const confirm = useConfirm()
  const navigate = Route.useNavigate()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [editing, setEditing] = useState(false)
  const [partDialog, setPartDialog] = useState<PartPublic | "new" | null>(null)
  const [dispatching, setDispatching] = useState<PartPublic | null>(null)
  const project = useQuery({
    ...productionGetProjectOptions({ path: { project_id: projectId } }),
    refetchInterval: 15_000,
  })
  const removeProject = useMutation({
    mutationFn: () =>
      ProductionService.deleteProject({ path: { project_id: projectId } }),
    onSuccess: () => {
      showSuccessToast("Project deleted")
      void refreshProduction(cache)
      void navigate({ to: "/projects" })
    },
    onError: handleError.bind(showErrorToast),
  })
  const removePart = useMutation({
    mutationFn: (id: string) =>
      ProductionService.deletePart({ path: { part_id: id } }),
    onSuccess: () => {
      showSuccessToast("Part deleted")
      void refreshProduction(cache)
    },
    onError: handleError.bind(showErrorToast),
  })
  const canOperate = can("printers:operate")
  const data = project.data
  return (
    <div className="space-y-6">
      <Link
        to="/projects"
        className="inline-flex items-center gap-2 text-sm hover:underline"
      >
        <ArrowLeft className="size-4" />
        Back to projects
      </Link>
      <QueryState
        pending={project.isPending}
        error={project.isError}
        loadingMessage="Loading project…"
        errorMessage="Unable to load the project."
        onRetry={() => void project.refetch()}
      />
      {data && (
        <>
          <PageHeader
            title={data.name}
            description={data.description || "Production project"}
            actions={
              canOperate && (
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" onClick={() => setEditing(true)}>
                    <Pencil /> Edit project
                  </Button>
                  <Button
                    variant="outline"
                    disabled={removeProject.isPending}
                    onClick={async () => {
                      if (
                        await confirm({
                          title: `Delete ${data.name}?`,
                          description:
                            "Parts and their print history are deleted. Print files stay in the library.",
                          confirmLabel: "Delete project",
                          destructive: true,
                        })
                      )
                        removeProject.mutate()
                    }}
                  >
                    <Trash2 /> Delete
                  </Button>
                </div>
              )
            }
          />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge variant={projectVariant(data.status) ?? "secondary"}>
              {projectStatuses[data.status]}
            </Badge>
            <Badge variant="outline">Priority {data.priority}</Badge>
            <Badge variant={data.auto_dispatch ? "info" : "outline"}>
              {data.auto_dispatch ? "Automatic dispatch" : "Manual dispatch"}
            </Badge>
            {data.printer_group && (
              <Badge variant="outline">Group {data.printer_group}</Badge>
            )}
            {data.filament_type && (
              <Badge variant="outline">
                {[data.filament_type, data.filament_color]
                  .filter(Boolean)
                  .join(" ")}
              </Badge>
            )}
          </div>
          <dl
            className="grid gap-4 text-sm sm:grid-cols-3"
            aria-label="Project costs"
          >
            {[
              {
                label: "Estimated cost",
                value: formatMoney(data.estimated_cost, data.currency),
                hint: "Target quantity with default power and machine rate",
              },
              {
                label: "Spent so far",
                value: formatMoney(data.actual_cost, data.currency),
                hint: "Recorded prints, failed ones included",
              },
              {
                label: "Cost per good piece",
                value: formatMoney(data.unit_cost, data.currency),
                hint: "Confirmed plates divided by good pieces",
              },
            ].map((item) => (
              <div key={item.label} className="rounded-md border p-3">
                <dt className="text-muted-foreground" title={item.hint}>
                  {item.label}
                </dt>
                <dd className="text-lg font-semibold">{item.value}</dd>
              </div>
            ))}
          </dl>
          <section className="space-y-3" aria-label="Parts">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold">Parts</h2>
              {canOperate && (
                <Button size="sm" onClick={() => setPartDialog("new")}>
                  <Plus /> Add part
                </Button>
              )}
            </div>
            {data.parts.length === 0 ? (
              <EmptyState
                compact
                icon={Plus}
                title="No parts yet"
                description="Add parts with target quantities and print files."
              />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Part</TableHead>
                    <TableHead className="w-64">Progress</TableHead>
                    <TableHead>In progress</TableHead>
                    <TableHead>Files</TableHead>
                    <TableHead title="Estimated / actual cost per good piece">
                      Cost per piece
                    </TableHead>
                    <TableHead>
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.parts.map((part) => {
                    const percent = Math.min(
                      100,
                      Math.round((part.completed_qty / part.target_qty) * 100),
                    )
                    return (
                      <TableRow key={part.id}>
                        <TableCell className="font-medium">
                          {part.name}
                        </TableCell>
                        <TableCell>
                          <div className="space-y-1">
                            <div className="text-xs">
                              {part.completed_qty} / {part.target_qty}
                              {part.remaining_qty === 0 &&
                              part.completed_qty >= part.target_qty
                                ? " · done"
                                : ` · ${part.remaining_qty} to start`}
                            </div>
                            <Progress
                              className="h-1.5"
                              value={percent}
                              aria-label={`${part.name} progress`}
                            />
                          </div>
                        </TableCell>
                        <TableCell>{part.in_progress_qty || "—"}</TableCell>
                        <TableCell className="max-w-64 whitespace-normal">
                          <div className="flex flex-wrap gap-1">
                            {part.files.map((file) => (
                              <Badge
                                key={file.id}
                                variant="outline"
                                title={file.filename}
                              >
                                {file.printer_model ?? "Any printer"} ·{" "}
                                {file.parts_per_plate}×
                              </Badge>
                            ))}
                            {!part.files.length && (
                              <span className="text-xs text-muted-foreground">
                                No files
                              </span>
                            )}
                          </div>
                        </TableCell>
                        <TableCell>
                          <div title="Estimated">
                            {formatMoney(
                              part.estimated_unit_cost,
                              part.currency,
                            )}
                          </div>
                          {part.unit_cost != null && (
                            <div
                              className="text-xs text-muted-foreground"
                              title={`Actual over ${part.good_qty} good pieces`}
                            >
                              actual{" "}
                              {formatMoney(part.unit_cost, part.currency)}
                            </div>
                          )}
                        </TableCell>
                        <TableCell>
                          {canOperate && (
                            <div className="flex items-center justify-end gap-1">
                              <IconButton
                                label={`Print ${part.name} now`}
                                disabled={
                                  !part.files.length ||
                                  data.status === "completed"
                                }
                                onClick={() => setDispatching(part)}
                              >
                                <Send />
                              </IconButton>
                              <RowActionsMenu
                                label={`Actions for ${part.name}`}
                                actions={[
                                  {
                                    label: "Edit",
                                    icon: <Pencil />,
                                    onSelect: () => setPartDialog(part),
                                  },
                                  {
                                    label: "Delete",
                                    icon: <Trash2 />,
                                    destructive: true,
                                    disabled: removePart.isPending,
                                    onSelect: async () => {
                                      if (
                                        await confirm({
                                          title: `Delete ${part.name}?`,
                                          confirmLabel: "Delete part",
                                          destructive: true,
                                        })
                                      )
                                        removePart.mutate(part.id)
                                    },
                                  },
                                ]}
                              />
                            </div>
                          )}
                        </TableCell>
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            )}
          </section>
          <DispatchList title="Plates" projectId={projectId} />
          {editing && (
            <ProjectDialog
              project={data}
              onClose={() => setEditing(false)}
              onSaved={() => setEditing(false)}
            />
          )}
          {partDialog && (
            <PartDialog
              projectId={projectId}
              part={partDialog === "new" ? undefined : partDialog}
              onClose={() => setPartDialog(null)}
            />
          )}
          {dispatching && (
            <DispatchPartDialog
              part={dispatching}
              onClose={() => setDispatching(null)}
            />
          )}
        </>
      )}
    </div>
  )
}
