import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import {
  AppWindow,
  Blocks,
  Bot,
  Briefcase,
  CalendarClock,
  Database,
  Factory,
  FileCode,
  Files,
  Fingerprint,
  Gauge,
  KeyRound,
  LayoutDashboard,
  Package,
  Printer,
  PrinterCheck,
  Puzzle,
  ScrollText,
  Server,
  Settings,
  Shield,
  ShieldCheck,
  Spool,
  StickyNote,
  Users,
} from "lucide-react"
import { pluginsReadPluginMenuOptions } from "@/client/@tanstack/react-query.gen"

import { SidebarAppearance } from "@/components/Common/Appearance"
import { LogoMark } from "@/components/Common/Logo"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
} from "@/components/ui/sidebar"
import useAppSettings from "@/hooks/useAppSettings"
import useAppsMenu from "@/hooks/useAppsMenu"
import useAuth from "@/hooks/useAuth"
import { type Item, Main } from "./Main"
import { User } from "./User"

const baseItems: Item[] = [
  { icon: LayoutDashboard, title: "Dashboard", path: "/" },
]

export function AppSidebar() {
  const { user: currentUser, can } = useAuth()
  const { data: settings } = useAppSettings()
  const appMenu = useAppsMenu()
  const pluginMenu = useQuery({
    ...pluginsReadPluginMenuOptions(),
    select: (menu) => menu.data,
    enabled: can("apps:read"),
    // The plugins page invalidates this on change; poll slowly for changes made elsewhere.
    refetchInterval: 60000,
  })
  const superuser = !!currentUser?.is_superuser

  const items: Item[] = [...baseItems]
  if (can("notes:read"))
    items.push({ icon: StickyNote, title: "Notes", path: "/notes" })
  if (can("apps:read"))
    items.push({
      icon: AppWindow,
      title: "Apps",
      path: "/applications",
      items: appMenu.data?.map((app) => ({
        icon: AppWindow,
        title: app.name,
        path: "/applications",
        search: { app: app.id },
      })),
    })
  if (can("apps:read") && pluginMenu.data?.length)
    items.push({
      icon: Package,
      title: "Plugin apps",
      items: pluginMenu.data.map((plugin) => ({
        icon: AppWindow,
        title: plugin.name,
        path: "/applications",
        search: { app: plugin.app_id },
      })),
    })
  const printerItems: Item[] = []
  if (can("printers:read"))
    printerItems.push(
      { icon: Gauge, title: "Fleet", path: "/fleet" },
      { icon: Printer, title: "Printers", path: "/printer-dashboard" },
      { icon: Files, title: "Print files", path: "/print-files" },
      { icon: Factory, title: "Projects", path: "/projects" },
      { icon: CalendarClock, title: "Schedule", path: "/schedule" },
    )

  const accessItems: Item[] = []
  if (superuser)
    accessItems.push({
      icon: Users,
      title: "Users",
      path: "/admin",
      search: { tab: "users" },
    })
  if (can("admin:rbac_manage"))
    accessItems.push(
      {
        icon: Shield,
        title: "Roles",
        path: "/admin",
        search: { tab: "roles" },
      },
      {
        icon: ShieldCheck,
        title: "Permissions",
        path: "/admin",
        search: { tab: "permissions" },
      },
    )
  if (can("oidc:read"))
    accessItems.push({ icon: Fingerprint, title: "OIDC / SSO", path: "/oidc" })
  if (can("api_keys:manage"))
    accessItems.push({ icon: KeyRound, title: "API Keys", path: "/keys" })

  const systemItems: Item[] = []
  if (superuser)
    systemItems.push({
      icon: Settings,
      title: "App settings",
      path: "/app-settings",
    })
  if (can("apps:read") && can("apps:manage"))
    systemItems.push({ icon: Blocks, title: "App management", path: "/apps" })
  if (superuser)
    systemItems.push(
      { icon: Puzzle, title: "Plugins", path: "/plugins" },
      { icon: Server, title: "Workers", path: "/workers" },
      { icon: Bot, title: "Agents", path: "/agents" },
      { icon: Briefcase, title: "Jobs", path: "/jobs" },
      { icon: PrinterCheck, title: "Printer management", path: "/printers" },
      { icon: Spool, title: "Filament library", path: "/filaments" },
      { icon: Database, title: "Datastore", path: "/datastore" },
    )
  if (can("audit:read"))
    systemItems.push({ icon: ScrollText, title: "Logs", path: "/logs" })
  if (superuser)
    systemItems.push({ icon: FileCode, title: "API Docs", path: "/api-docs" })

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" tooltip="Dashboard" asChild>
              <Link to="/">
                <LogoMark className="size-8! shrink-0" />
                <div className="grid flex-1 text-left leading-tight">
                  <span className="truncate font-semibold">
                    {settings?.app_name || "Apps"}
                  </span>
                  <span className="truncate text-xs text-muted-foreground">
                    sstr-dev
                  </span>
                </div>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <Main items={items} />
        {printerItems.length > 0 && (
          <Main label="Printers" items={printerItems} />
        )}
        {accessItems.length > 0 && <Main label="Access" items={accessItems} />}
        {systemItems.length > 0 && <Main label="System" items={systemItems} />}
      </SidebarContent>
      <SidebarFooter>
        <SidebarAppearance />
        <User user={currentUser} />
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}

export default AppSidebar
