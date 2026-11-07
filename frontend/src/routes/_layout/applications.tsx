import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Link, redirect } from "@tanstack/react-router"
import { AppWindow, ExternalLink } from "lucide-react"

import { type ApplicationMenuItem, AppsService, UsersService } from "@/client"
import {
  AccessNotice,
  ErrorNotice,
  WarningNotice,
} from "@/components/Common/Notice"
import { LoadingState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Iframe } from "@/components/ui/iframe"
import useAppsMenu from "@/hooks/useAppsMenu"
import useAuth, { hasPermission } from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/applications")({
  staticData: { breadcrumb: "Apps" },
  component: Applications,
  validateSearch: (search: Record<string, unknown>): { app?: string } => ({
    app: typeof search.app === "string" ? search.app : undefined,
  }),
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!hasPermission(user, "apps:read")) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Apps" }],
  }),
})

function AppView({ app }: { app: ApplicationMenuItem }) {
  const { user } = useAuth()
  const launch = useQuery({
    queryKey: ["app_launch", user?.id, app.id],
    queryFn: async () =>
      (await AppsService.launchApplication({ path: { app_id: app.id } })).data,
    enabled: app.ready,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  })
  const token = launch.data?.session_token
  const renewalInterval = Math.max(
    1000,
    Math.floor(
      ((launch.data?.expires_at ?? 0) * 1000 - launch.dataUpdatedAt) / 3,
    ),
  )
  const renewal = useQuery({
    queryKey: ["app_session", user?.id, app.id, token],
    queryFn: async ({ signal }) =>
      (
        await AppsService.renewApplicationSession({
          path: { app_id: app.id },
          body: { session_token: token! },
          signal,
        })
      ).data,
    enabled: Boolean(token),
    retry: false,
    gcTime: 0,
    refetchInterval: renewalInterval,
    refetchIntervalInBackground: true,
    refetchOnWindowFocus: "always",
    refetchOnReconnect: "always",
  })
  const url = launch.data?.url
  const src = url?.startsWith("/")
    ? `${(import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "")}${url}`
    : url
  return (
    <div
      className={
        app.embedded && app.frame_maximized
          ? "flex min-h-0 flex-1 flex-col gap-4"
          : "space-y-4"
      }
    >
      <h2 data-page-title className="text-lg font-semibold">
        {app.name}
      </h2>
      <p data-page-description className="text-sm text-muted-foreground">
        {app.description}
      </p>
      {!app.ready ? (
        <p role="status">This application has not been installed yet.</p>
      ) : launch.isError ? (
        <ErrorNotice>
          Unable to launch this application. Access may have changed or the
          release may be unavailable.
        </ErrorNotice>
      ) : launch.isPending ? (
        <p role="status">Opening application…</p>
      ) : (
        src && (
          <>
            {renewal.isError && (
              <WarningNotice title="App session renewal failed">
                <p>
                  The app remains open, but new file requests may fail. Check
                  your connection and sign-in; if the session expired or access
                  changed, reopen the app.
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={renewal.isFetching}
                  onClick={() => {
                    void renewal.refetch()
                  }}
                >
                  Retry renewal
                </Button>
              </WarningNotice>
            )}
            {app.embedded ? (
              <div
                className={
                  app.frame_maximized
                    ? "min-h-0 flex-1 [&>div]:h-full"
                    : undefined
                }
              >
                <Iframe
                  key={launch.dataUpdatedAt}
                  src={src}
                  title={app.name}
                  loading="eager"
                  referrerPolicy="no-referrer"
                  sandbox={
                    app.install_method === "external"
                      ? undefined
                      : `allow-scripts allow-forms allow-downloads${launch.data.trusted_content ? " allow-same-origin" : ""}`
                  }
                  allow={
                    launch.data.trusted_content
                      ? "serial; usb; fullscreen"
                      : undefined
                  }
                  className={
                    app.frame_maximized
                      ? "h-full bg-white"
                      : "h-[calc(100dvh-16rem)] min-h-96 bg-white"
                  }
                />
              </div>
            ) : (
              <Button asChild>
                <a
                  href={src}
                  target="_blank"
                  rel="noopener noreferrer"
                  referrerPolicy="no-referrer"
                >
                  <ExternalLink />
                  Open application
                </a>
              </Button>
            )}
          </>
        )
      )}
    </div>
  )
}

function Applications() {
  const { can } = useAuth()
  const menu = useAppsMenu()
  const { app: appId } = Route.useSearch()
  if (!can("apps:read"))
    return (
      <AccessNotice>
        You do not have permission to view applications.
      </AccessNotice>
    )
  const selected = menu.data?.find((app) => app.id === appId)
  return (
    <div
      className={
        selected?.embedded && selected.frame_maximized
          ? "flex h-full min-h-0 flex-col gap-4"
          : "space-y-4"
      }
    >
      {!selected && (
        <div>
          <h1 data-page-title className="text-xl font-semibold">
            My apps
          </h1>
          <p data-page-description className="text-sm text-muted-foreground">
            Applications available to your account.
          </p>
        </div>
      )}
      {menu.isPending ? (
        <LoadingState message="Loading applications…" shape="cards" />
      ) : menu.isError ? (
        <ErrorNotice
          onRetry={() => {
            void menu.refetch()
          }}
        >
          Unable to load applications.
        </ErrorNotice>
      ) : appId ? (
        selected ? (
          <AppView key={selected.id} app={selected} />
        ) : (
          <AccessNotice>
            This application is unavailable or you do not have launch
            permission.
          </AccessNotice>
        )
      ) : menu.data.length === 0 ? (
        <p className="text-muted-foreground">
          No applications are available to your account.
        </p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {menu.data.map((app) => (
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
                <AppWindow className="size-5 shrink-0" />
                <h2 className="font-semibold">{app.name}</h2>
              </div>
              <p className="text-sm text-muted-foreground">{app.description}</p>
              <div className="flex flex-wrap gap-2">
                <Badge variant="secondary">{app.category}</Badge>
                {!app.ready && <Badge variant="outline">Not installed</Badge>}
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}
