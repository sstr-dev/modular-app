import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { Factory, Play, Plus } from "lucide-react"
import { useState } from "react"
import { PrintersService, ProductionService } from "@/client"
import { productionListProjectsOptions } from "@/client/@tanstack/react-query.gen"
import { CsvExportButton } from "@/components/Common/CsvExportButton"
import { EmptyState } from "@/components/Common/EmptyState"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { formatMoney } from "@/components/Printers/Costs/format"
import {
  projectStatuses,
  projectVariant,
  refreshProduction,
} from "@/components/Production/common"
import { DispatchList } from "@/components/Production/Dispatches"
import { ProjectDialog } from "@/components/Production/ProjectDialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import { Progress } from "@/components/ui/progress"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

export const Route = createFileRoute("/_layout/projects")({
  staticData: { breadcrumb: "Projects" },
  component: Projects,
  head: () => ({ meta: [{ title: "Projects" }] }),
})

function Projects() {
  const { can } = useAuth()
  const cache = useQueryClient()
  const navigate = Route.useNavigate()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [status, setStatus] = useState("")
  const [creating, setCreating] = useState(false)
  const projects = useQuery({
    ...productionListProjectsOptions({
      query: status
        ? { status: status as keyof typeof projectStatuses }
        : undefined,
    }),
    enabled: can("printers:read"),
    refetchInterval: 30_000,
  })
  const run = useMutation({
    mutationFn: async () => (await ProductionService.runDispatcher()).data,
    onSuccess: (data) => {
      showSuccessToast(
        data.dispatched
          ? `${data.dispatched} plates dispatched`
          : "No idle printer matched an open part",
      )
      void refreshProduction(cache)
    },
    onError: handleError.bind(showErrorToast),
  })
  if (!can("printers:read"))
    return <p>You do not have permission to view projects.</p>
  return (
    <div className="space-y-6">
      <PageHeader
        title="Projects"
        description="Production runs: parts with target quantities, printed plate by plate with operator sign-off."
        actions={
          <div className="flex flex-wrap gap-2">
            <CsvExportButton
              name="projects"
              fetch={async () =>
                (await PrintersService.exportProjects({ responseType: "blob" }))
                  .data
              }
            />
            {can("printers:operate") && (
              <>
                <LoadingButton
                  variant="outline"
                  loading={run.isPending}
                  onClick={() => run.mutate()}
                >
                  <Play /> Dispatch now
                </LoadingButton>
                <Button onClick={() => setCreating(true)}>
                  <Plus /> New project
                </Button>
              </>
            )}
          </div>
        }
      />
      <div className="max-w-xs space-y-2">
        <label htmlFor="project-filter" className="text-sm font-medium">
          Status
        </label>
        <NativeSelect
          id="project-filter"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
        >
          <option value="">All projects</option>
          {Object.entries(projectStatuses).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </NativeSelect>
      </div>
      <QueryState
        pending={projects.isPending}
        error={projects.isError}
        loadingMessage="Loading projects…"
        errorMessage="Unable to load projects."
        onRetry={() => void projects.refetch()}
      />
      {projects.data?.count === 0 && (
        <EmptyState
          icon={Factory}
          title="No projects"
          description="Create a project, add parts with print files and activate it."
        />
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {projects.data?.data.map((project) => {
          const percent = project.target_qty
            ? Math.round((project.completed_qty / project.target_qty) * 100)
            : 0
          return (
            <Link
              key={project.id}
              to="/projects/$projectId"
              params={{ projectId: project.id }}
              className={cardVariants({
                interactive: true,
                className: "space-y-3 p-5 hover:border-primary",
              })}
            >
              <div className="flex items-start justify-between gap-2">
                <h2 className="truncate text-lg font-semibold">
                  {project.name}
                </h2>
                <Badge variant={projectVariant(project.status) ?? "secondary"}>
                  {projectStatuses[project.status]}
                </Badge>
              </div>
              <p className="text-sm text-muted-foreground">
                {project.part_count} parts · {project.open_parts} open ·
                priority {project.priority}
                {project.auto_dispatch ? " · automatic" : ""}
              </p>
              <div className="space-y-1">
                <div className="flex justify-between text-sm">
                  <span>
                    {project.completed_qty} / {project.target_qty}
                  </span>
                  <span>{percent}%</span>
                </div>
                <Progress
                  value={percent}
                  aria-label={`${project.name} progress`}
                />
              </div>
              {(project.estimated_cost != null ||
                project.actual_cost != null) && (
                <p className="text-xs text-muted-foreground">
                  {[
                    project.estimated_cost != null
                      ? `est. ${formatMoney(project.estimated_cost, project.currency)}`
                      : null,
                    project.actual_cost != null
                      ? `spent ${formatMoney(project.actual_cost, project.currency)}`
                      : null,
                    project.unit_cost != null
                      ? `${formatMoney(project.unit_cost, project.currency)} / piece`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              )}
            </Link>
          )
        })}
      </div>
      <DispatchList title="Plates in progress" activeOnly />
      {creating && (
        <ProjectDialog
          onClose={() => setCreating(false)}
          onSaved={(project) => {
            setCreating(false)
            void navigate({
              to: "/projects/$projectId",
              params: { projectId: project.id },
            })
          }}
        />
      )}
    </div>
  )
}
