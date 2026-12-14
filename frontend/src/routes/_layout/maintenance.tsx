import { createFileRoute } from "@tanstack/react-router"
import { AccessNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import {
  KIND_FILTERS,
  type KindFilter,
  MaintenanceOverview,
  STATUS_FILTERS,
  type StatusFilter,
} from "@/components/Maintenance/MaintenanceOverview"
import { TemplateList } from "@/components/Maintenance/Templates"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"

type Search = {
  status?: StatusFilter
  kind?: KindFilter
  tab?: "templates"
}

export const Route = createFileRoute("/_layout/maintenance")({
  staticData: { breadcrumb: "Maintenance" },
  validateSearch: (search: Record<string, unknown>): Search => ({
    status:
      typeof search.status === "string" && search.status in STATUS_FILTERS
        ? (search.status as StatusFilter)
        : undefined,
    kind:
      typeof search.kind === "string" && search.kind in KIND_FILTERS
        ? (search.kind as KindFilter)
        : undefined,
    tab: search.tab === "templates" ? "templates" : undefined,
  }),
  component: MaintenancePage,
  head: () => ({ meta: [{ title: "Maintenance" }] }),
})

function MaintenancePage() {
  const { can } = useAuth()
  const { status = "attention", kind = "all", tab } = Route.useSearch()
  const navigate = Route.useNavigate()
  const allowed =
    (can("printers:read") && can("printers:details")) || can("assets:read")
  const overview = (
    <MaintenanceOverview
      status={status}
      kind={kind}
      onChange={(filters) =>
        void navigate({
          search: {
            status: filters.status === "attention" ? undefined : filters.status,
            kind: filters.kind === "all" ? undefined : filters.kind,
          },
          replace: true,
        })
      }
    />
  )
  return (
    <div className="space-y-6">
      <PageHeader
        title="Maintenance"
        description="Recurring maintenance of printers and assets, most urgent first."
      />
      {!allowed ? (
        <AccessNotice>
          You need access to printer details or assets to see maintenance.
        </AccessNotice>
      ) : can("maintenance:manage") ? (
        <Tabs
          value={tab ?? "tasks"}
          onValueChange={(value) =>
            void navigate({
              search: value === "templates" ? { tab: "templates" } : {},
              replace: true,
            })
          }
        >
          <TabsList>
            <TabsTrigger value="tasks">Tasks</TabsTrigger>
            <TabsTrigger value="templates">Templates</TabsTrigger>
          </TabsList>
          <TabsContent value="tasks" className="pt-2">
            {overview}
          </TabsContent>
          <TabsContent value="templates" className="pt-2">
            <TemplateList />
          </TabsContent>
        </Tabs>
      ) : (
        overview
      )}
    </div>
  )
}
