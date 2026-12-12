import { useIsFetching, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  createFileRoute,
  Link,
  type LinkProps,
  Outlet,
  redirect,
  retainSearchParams,
  useMatches,
  useRouterState,
} from "@tanstack/react-router"
import { EllipsisVertical, ExternalLink, RefreshCw } from "lucide-react"
import { Fragment, type ReactNode, useRef, useState } from "react"
import { ADMIN_PATHS } from "@/components/Admin/sections"
import { Footer } from "@/components/Common/Footer"
import { IconButton } from "@/components/Common/IconButton"
import { TagScanWatcher } from "@/components/Printers/Nfc/TagScans"
import AppSidebar from "@/components/Sidebar/AppSidebar"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Separator } from "@/components/ui/separator"
import {
  SidebarInset,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useAppearanceSync } from "@/hooks/useAppearance"
import { readPublicAppSettings } from "@/hooks/useAppSettings"
import useAppsMenu from "@/hooks/useAppsMenu"
import useAuth, { isLoggedIn } from "@/hooks/useAuth"
import { refreshSession } from "@/lib/session"

declare module "@tanstack/react-router" {
  interface StaticDataRouteOption {
    breadcrumb?: ReactNode
    /** Crumb linking back to the list a detail page belongs to. */
    breadcrumbParent?: { label: string; to: string }
  }
}

export const Route = createFileRoute("/_layout")({
  component: Layout,
  validateSearch: (
    search: Record<string, unknown>,
  ): {
    sidebar?: boolean
    header?: boolean
    breadcrumb?: boolean
    footer?: boolean
  } => ({
    sidebar:
      search.sidebar === false || search.sidebar === "false"
        ? false
        : undefined,
    breadcrumb:
      search.breadcrumb === false || search.breadcrumb === "false"
        ? false
        : undefined,
    header:
      search.header === false || search.header === "false" ? false : undefined,
    footer:
      search.footer === false || search.footer === "false" ? false : undefined,
  }),
  search: {
    middlewares: [
      retainSearchParams(["sidebar", "header", "footer", "breadcrumb"]),
    ],
  },
  beforeLoad: async ({ location }) => {
    if (!isLoggedIn()) {
      const settings = await readPublicAppSettings()
      if (settings.auth_mode !== "required") {
        if (location.pathname !== "/") throw redirect({ to: "/" })
        return
      }
      throw redirect({
        to: "/login",
      })
    }
  },
})

function Layout() {
  const queryClient = useQueryClient()
  const { user } = useAuth()
  useAppearanceSync()
  // Sliding session: a fresh token while the app is used (hourly, on focus);
  // a session that ended signs out via the query error handler.
  useQuery({
    queryKey: ["session-refresh"],
    queryFn: async () => {
      await refreshSession()
      return Date.now()
    },
    enabled: isLoggedIn(),
    refetchInterval: 60 * 60 * 1000,
    refetchOnWindowFocus: true,
    staleTime: 5 * 60 * 1000,
    retry: false,
  })
  const contentRef = useRef<HTMLElement>(null)
  const [frames, setFrames] = useState<{ url: string; title: string }[]>([])
  const refreshFrames = (open: boolean) => {
    if (!open) return
    const available: { url: string; title: string }[] = []
    for (const frame of contentRef.current?.querySelectorAll("iframe") ?? []) {
      if (frame.hasAttribute("srcdoc") || !frame.getAttribute("src")) continue
      let source = frame.src
      try {
        const current = frame.contentWindow?.location.href
        if (current && current !== "about:blank") source = current
      } catch {
        // Cross-origin frames expose only their configured source URL.
      }
      const url = new URL(source, window.location.href)
      if (url.protocol === "https:" || url.protocol === "http:") {
        available.push({ url: url.href, title: frame.title || "Frame" })
      }
    }
    setFrames(available)
  }
  const openPageWindow = (mode: "full" | "header" | "content") => {
    const url = new URL(window.location.href)
    for (const parameter of ["header", "sidebar", "footer"]) {
      if (mode === "full" || (mode === "header" && parameter === "header"))
        url.searchParams.delete(parameter)
      else url.searchParams.set(parameter, "false")
    }
    if (mode !== "content") url.searchParams.delete("breadcrumb")
    window.open(url.href, "_blank", "popup,noopener,noreferrer")
  }
  const appsMenu = useAppsMenu()
  const matches = useMatches()
  const location = useRouterState({ select: (state) => state.location })
  const crumbs: { label: ReactNode; path: string; link?: boolean }[] =
    matches.flatMap((match) => [
      ...(match.staticData.breadcrumbParent
        ? [
            {
              label: match.staticData.breadcrumbParent.label,
              path: match.staticData.breadcrumbParent.to,
              link: true,
            },
          ]
        : []),
      ...(match.staticData.breadcrumb
        ? [{ label: match.staticData.breadcrumb, path: match.pathname }]
        : []),
    ])
  const tabLabels: Record<string, Record<string, string>> = {
    "/admin": { users: "Users", roles: "Roles", permissions: "Permissions" },
    "/settings": {
      "my-profile": "My profile",
      password: "Password",
      "api-keys": "API Keys",
      "danger-zone": "Danger zone",
    },
  }
  const search = location.search as Record<string, unknown>
  const selectedApp =
    location.pathname === "/applications"
      ? appsMenu.data?.find((app) => app.id === search.app)
      : undefined
  const launchKey = ["app_launch", user?.id, selectedApp?.id]
  const reloading = useIsFetching({ queryKey: launchKey, exact: true }) > 0
  const maximized = selectedApp?.embedded && selectedApp.frame_maximized
  if (selectedApp)
    crumbs.push({ label: selectedApp.name, path: location.pathname })
  if (ADMIN_PATHS.includes(location.pathname))
    crumbs.unshift({ label: "Administration", path: "/administration" })
  const tab = typeof search.tab === "string" ? search.tab : ""
  const tabLabel = tabLabels[location.pathname]?.[tab]
  if (tabLabel) crumbs.push({ label: tabLabel, path: location.pathname })
  const {
    sidebar = true,
    header = true,
    footer = true,
    breadcrumb = true,
  } = Route.useSearch()
  if (!isLoggedIn())
    return (
      <div className="flex min-h-svh flex-col">
        <main className="flex-1 p-8">
          <Outlet />
        </main>
        <Footer />
      </div>
    )
  return (
    <SidebarProvider>
      {sidebar && <AppSidebar />}
      <SidebarInset
        className={
          maximized
            ? "h-dvh min-h-0 overflow-hidden md:peer-data-[variant=inset]:h-[calc(100dvh-1rem)]"
            : undefined
        }
      >
        {header && (
          <header className="sticky top-0 z-10 flex h-12 shrink-0 items-center gap-2 border-b bg-background px-4">
            <div className="flex flex-1 items-center gap-2 px-3">
              {sidebar && (
                <Tooltip delayDuration={300}>
                  <TooltipTrigger asChild>
                    <SidebarTrigger className="-ml-1 text-muted-foreground" />
                  </TooltipTrigger>
                  <TooltipContent side="bottom">Toggle sidebar</TooltipContent>
                </Tooltip>
              )}
              {sidebar && breadcrumb && (
                <Separator
                  orientation="vertical"
                  className="mr-2 data-[orientation=vertical]:h-4"
                />
              )}
              {breadcrumb && crumbs.length > 0 && (
                <Breadcrumb>
                  <BreadcrumbList>
                    {location.pathname !== "/" && (
                      <>
                        <BreadcrumbItem>
                          <BreadcrumbLink asChild>
                            <Link to="/">Dashboard</Link>
                          </BreadcrumbLink>
                        </BreadcrumbItem>
                        <BreadcrumbSeparator />
                      </>
                    )}
                    {crumbs.map((crumb, index) => (
                      <Fragment key={`${crumb.path}-${crumb.label}`}>
                        {index > 0 && <BreadcrumbSeparator />}
                        <BreadcrumbItem>
                          {index === crumbs.length - 1 ? (
                            <BreadcrumbPage>{crumb.label}</BreadcrumbPage>
                          ) : crumb.path === "/administration" ? (
                            <BreadcrumbLink asChild>
                              <Link to="/administration">{crumb.label}</Link>
                            </BreadcrumbLink>
                          ) : crumb.link ? (
                            <BreadcrumbLink asChild>
                              <Link to={crumb.path as LinkProps["to"]}>
                                {crumb.label}
                              </Link>
                            </BreadcrumbLink>
                          ) : crumb.path === "/applications" ? (
                            <BreadcrumbLink asChild>
                              <Link
                                to="/applications"
                                search={{ app: undefined }}
                              >
                                {crumb.label}
                              </Link>
                            </BreadcrumbLink>
                          ) : (
                            <span>{crumb.label}</span>
                          )}
                        </BreadcrumbItem>
                      </Fragment>
                    ))}
                  </BreadcrumbList>
                </Breadcrumb>
              )}
            </div>
            <div className="ml-auto px-3">
              <DropdownMenu onOpenChange={refreshFrames}>
                <DropdownMenuTrigger asChild>
                  <IconButton label="Page actions">
                    <EllipsisVertical />
                  </IconButton>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {selectedApp?.ready && (
                    <DropdownMenuItem
                      disabled={reloading}
                      onSelect={() => {
                        void queryClient.refetchQueries({
                          queryKey: launchKey,
                          exact: true,
                          type: "active",
                        })
                      }}
                    >
                      <RefreshCw />
                      Reload app
                    </DropdownMenuItem>
                  )}
                  <DropdownMenuLabel>Open page in new window</DropdownMenuLabel>
                  <DropdownMenuItem onSelect={() => openPageWindow("full")}>
                    <ExternalLink />
                    With header, sidebar and footer
                  </DropdownMenuItem>
                  <DropdownMenuItem onSelect={() => openPageWindow("header")}>
                    <ExternalLink />
                    With header
                  </DropdownMenuItem>
                  <DropdownMenuItem onSelect={() => openPageWindow("content")}>
                    <ExternalLink />
                    Without header, sidebar and footer
                  </DropdownMenuItem>
                  {frames.map((frame, index) => (
                    <DropdownMenuItem
                      key={`${frame.url}-${index}`}
                      onSelect={() =>
                        window.open(
                          frame.url,
                          "_blank",
                          "popup,noopener,noreferrer",
                        )
                      }
                    >
                      <ExternalLink />
                      {frames.length === 1
                        ? "Frame content only"
                        : `Frame content: ${frame.title}`}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </header>
        )}
        <main
          ref={contentRef}
          className={`flex-1 p-4 md:p-6 ${maximized ? "flex min-h-0 flex-col overflow-auto" : ""} ${header && breadcrumb && crumbs.length > 0 ? "[&_[data-page-title]]:hidden [&_[data-page-description]]:hidden" : ""}`}
        >
          <div
            className={`mx-auto w-full max-w-full ${maximized ? "min-h-0 flex-1" : ""}`}
          >
            <Outlet />
          </div>
        </main>
        {footer && <Footer />}
      </SidebarInset>
      <TagScanWatcher />
    </SidebarProvider>
  )
}
