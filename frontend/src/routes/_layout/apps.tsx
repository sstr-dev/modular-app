import { useQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { AppWindow, Plus } from "lucide-react"
import { useState } from "react"

import { type ApplicationPublic, UsersService } from "@/client"
import { appsReadApplicationsOptions } from "@/client/@tanstack/react-query.gen"
import { AppDetails } from "@/components/Apps/AppDetails"
import { AppEditor } from "@/components/Apps/AppEditor"
import { installMethods } from "@/components/Apps/schema"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { EmptyState } from "@/components/Common/EmptyState"
import { AccessNotice, ErrorNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { Pager } from "@/components/Common/Pager"
import { LoadingState } from "@/components/Common/QueryState"
import { useSavedFilters } from "@/components/Common/SavedFilters"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import useAuth, { hasPermission } from "@/hooks/useAuth"
import { cn } from "@/lib/utils"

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

const PAGE_SIZE = 20

function Apps() {
  const { can, user } = useAuth()
  const allowed = can("apps:read") && can("apps:manage")
  const remembered = useSavedFilters("apps", user?.id, { page: "0" })
  const page = Math.max(0, Number.parseInt(remembered.filters.page, 10) || 0)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  // Last opened app: keys the panel so its state resets per app, while closing
  // keeps the same instance (close animation, focus returns to the card).
  const [panelKey, setPanelKey] = useState("")
  // undefined: closed, null: new application, otherwise the app being edited.
  const [editing, setEditing] = useState<ApplicationPublic | null>()
  const catalog = useQuery({
    ...appsReadApplicationsOptions({
      query: { skip: page * PAGE_SIZE, limit: PAGE_SIZE },
    }),
    enabled: allowed,
    refetchInterval: 10000,
  })
  const selected = catalog.data?.data.find((app) => app.id === selectedId)
  const changePage = (next: number) => {
    remembered.setFilters({ page: String(next) })
    setSelectedId(null)
  }
  if (!allowed)
    return (
      <AccessNotice>
        You do not have permission to manage applications.
      </AccessNotice>
    )
  const newApp = (
    <Button onClick={() => setEditing(null)}>
      <Plus />
      New app
    </Button>
  )

  return (
    <div className="space-y-4">
      <PageHeader
        title="Apps"
        description="Manage the browser-app catalog and installed releases."
        actions={newApp}
      />
      <LiveFeedback
        updatedAt={catalog.dataUpdatedAt}
        fetching={catalog.isFetching}
        error={catalog.isError}
        interval={10}
      />
      <section className="space-y-3" aria-label="Applications">
        {catalog.isPending ? (
          <LoadingState message="Loading applications…" rows={4} />
        ) : catalog.isError ? (
          <ErrorNotice onRetry={() => catalog.refetch()}>
            Unable to load applications.
          </ErrorNotice>
        ) : (
          <>
            {catalog.data.data.length === 0 && (
              <EmptyState
                icon={AppWindow}
                title="No applications yet"
                description="Create an app to get started."
                action={newApp}
              />
            )}
            {catalog.data.data.map((app) => (
              <button
                type="button"
                key={app.id}
                aria-pressed={selectedId === app.id}
                className={cardVariants({
                  interactive: true,
                  className: cn(
                    "w-full space-y-2 p-4 text-left",
                    selectedId === app.id && "border-primary bg-muted/50",
                  ),
                })}
                onClick={() => {
                  setSelectedId(app.id)
                  setPanelKey(app.id)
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
                  {app.category} · {installMethods[app.install_method]} ·{" "}
                  {app.version || "No installed version"}
                </span>
              </button>
            ))}
            <Pager
              page={page}
              onPageChange={changePage}
              count={catalog.data.count}
              pageSize={PAGE_SIZE}
              noun="apps"
              busy={catalog.isFetching}
            />
          </>
        )}
      </section>
      <AppDetails
        key={panelKey}
        app={selected}
        open={!!selectedId}
        onClose={() => setSelectedId(null)}
        onEdit={setEditing}
        onDeleted={() => {
          setSelectedId(null)
          changePage(0)
        }}
      />
      {editing !== undefined && (
        <AppEditor
          key={editing?.id ?? "new"}
          app={editing ?? undefined}
          onClose={() => setEditing(undefined)}
        />
      )}
    </div>
  )
}
