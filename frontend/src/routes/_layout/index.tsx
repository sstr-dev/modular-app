import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { AppWindow, NotebookPen } from "lucide-react"
import { notesReadNotesOptions } from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { ErrorNotice } from "@/components/Common/Notice"
import { LoadingState } from "@/components/Common/QueryState"
import { EnergyChart } from "@/components/Printers/EnergyChart"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import useAppSettings from "@/hooks/useAppSettings"
import useAppsMenu from "@/hooks/useAppsMenu"
import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/")({
  staticData: { breadcrumb: "Dashboard" },
  component: Dashboard,
  head: () => ({
    meta: [
      {
        title: "Dashboard",
      },
    ],
  }),
})

function Dashboard() {
  const { user: currentUser, can } = useAuth()
  const notes = useQuery({
    ...notesReadNotesOptions({ query: { limit: 5 } }),
    enabled: can("notes:read"),
  })
  const settings = useAppSettings()
  const apps = useAppsMenu()
  const readyApps = apps.data?.filter((app) => app.ready) ?? []

  if (!currentUser)
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-bold">
          {settings.data?.app_name || "Apps"}
        </h1>
        <p>Welcome. Guest access does not include private data.</p>
        {settings.data?.auth_mode !== "disabled" && (
          <Button asChild>
            <Link to="/login">Log in</Link>
          </Button>
        )}
        <Link
          to="/login"
          search={{ admin: true }}
          className="block text-sm underline"
        >
          Administrator login
        </Link>
      </div>
    )
  return (
    <div className="space-y-6">
      <div>
        <h1 data-page-title className="text-2xl truncate max-w-sm">
          Hi, {currentUser?.full_name || currentUser?.email} 👋
        </h1>
        <p data-page-description className="text-sm text-muted-foreground">
          Welcome back, nice to see you again!!!
        </p>
      </div>
      {can("apps:read") && (
        <section aria-labelledby="dashboard-apps" className="space-y-4">
          <div className="flex items-center justify-between gap-3">
            <h2 id="dashboard-apps" className="text-xl font-semibold">
              Apps
            </h2>
            <Button asChild variant="outline">
              <Link to="/applications" search={{ app: undefined }}>
                View all
              </Link>
            </Button>
          </div>
          {apps.isPending ? (
            <LoadingState message="Loading apps…" shape="cards" />
          ) : apps.isError ? (
            <ErrorNotice
              onRetry={() => {
                void apps.refetch()
              }}
            >
              Unable to load apps.
            </ErrorNotice>
          ) : readyApps.length === 0 ? (
            <EmptyState
              compact
              icon={AppWindow}
              title="No apps are ready to launch yet"
            />
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {readyApps.map((app) => (
                <Link
                  key={app.id}
                  to="/applications"
                  search={{ app: app.id }}
                  className={cardVariants({
                    interactive: true,
                    className: "space-y-3 p-4",
                  })}
                >
                  <div className="flex items-center gap-2">
                    <AppWindow aria-hidden="true" className="size-5 shrink-0" />
                    <h3 className="font-semibold">{app.name}</h3>
                  </div>
                  {app.description && (
                    <p className="line-clamp-2 text-sm text-muted-foreground">
                      {app.description}
                    </p>
                  )}
                  <Badge variant="secondary">{app.category}</Badge>
                </Link>
              ))}
            </div>
          )}
        </section>
      )}
      {can("printers:read") && <EnergyChart compact />}
      {can("notes:read") && (
        <section aria-labelledby="dashboard-notes" className="space-y-4">
          <div className="flex items-center justify-between gap-3">
            <h2 id="dashboard-notes" className="text-xl font-semibold">
              Recent notes
            </h2>
            <Button asChild variant="outline">
              <Link to="/notes" search={{ note: undefined }}>
                View all
              </Link>
            </Button>
          </div>
          {notes.isPending ? (
            <LoadingState message="Loading notes…" />
          ) : notes.isError ? (
            <ErrorNotice
              onRetry={() => {
                void notes.refetch()
              }}
            >
              Unable to load notes.
            </ErrorNotice>
          ) : notes.data.data.length === 0 ? (
            <EmptyState compact icon={NotebookPen} title="No notes yet" />
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {notes.data.data.map((note) => (
                <Link
                  key={note.id}
                  to="/notes"
                  search={{ note: note.id }}
                  className={cardVariants({
                    interactive: true,
                    className: "space-y-2 p-4",
                  })}
                >
                  <h3 className="font-semibold">{note.title}</h3>
                  <p className="line-clamp-2 whitespace-pre-wrap text-sm text-muted-foreground">
                    {note.text}
                  </p>
                  <Badge variant="secondary">
                    {note.is_shared ? "Shared" : "Private"}
                  </Badge>
                </Link>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  )
}
