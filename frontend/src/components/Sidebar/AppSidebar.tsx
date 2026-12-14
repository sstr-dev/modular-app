import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import {
  AppWindow,
  Boxes,
  Building2,
  CalendarClock,
  Factory,
  FileSignature,
  Files,
  Gauge,
  History,
  KeyRound,
  LayoutDashboard,
  LibraryBig,
  MapPin,
  Network,
  Package,
  PackageOpen,
  Printer,
  ShieldCheck,
  StickyNote,
  Wrench,
} from "lucide-react"
import { pluginsReadPluginMenuOptions } from "@/client/@tanstack/react-query.gen"
import { ADMIN_PATHS, useAdminSections } from "@/components/Admin/sections"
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
import { PRODUCT_NAME } from "@/lib/product"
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
  const adminSections = useAdminSections()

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
  if (can("assets:read"))
    items.push({
      icon: Boxes,
      title: "Assets",
      path: "/assets",
      items: [
        { icon: Boxes, title: "All assets", path: "/assets" },
        {
          icon: MapPin,
          title: "Locations",
          path: "/assets",
          search: { tab: "locations" },
        },
        {
          icon: Building2,
          title: "Companies",
          path: "/assets",
          search: { tab: "companies" },
        },
        {
          icon: KeyRound,
          title: "Licenses",
          path: "/assets",
          search: { tab: "licenses" },
        },
        {
          icon: PackageOpen,
          title: "Consumables",
          path: "/assets",
          search: { tab: "consumables" },
        },
        {
          icon: FileSignature,
          title: "Contracts",
          path: "/assets",
          search: { tab: "contracts" },
        },
        {
          icon: Network,
          title: "Services",
          path: "/assets",
          search: { tab: "services" },
        },
      ],
    })
  items.push({ icon: LibraryBig, title: "Service catalog", path: "/catalog" })
  if ((can("printers:read") && can("printers:details")) || can("assets:read"))
    items.push({ icon: Wrench, title: "Maintenance", path: "/maintenance" })
  const printerItems: Item[] = []
  if (can("printers:read"))
    printerItems.push(
      { icon: Gauge, title: "Fleet", path: "/fleet" },
      { icon: Printer, title: "Printers", path: "/printer-dashboard" },
      { icon: Files, title: "Print files", path: "/print-files" },
      { icon: Factory, title: "Projects", path: "/projects" },
      { icon: CalendarClock, title: "Schedule", path: "/schedule" },
    )
  if (can("printers:read") && can("printers:details"))
    printerItems.splice(2, 0, {
      icon: History,
      title: "Print history",
      path: "/print-jobs",
    })

  const adminItems: Item[] = adminSections.length
    ? [
        {
          icon: ShieldCheck,
          title: "Administration",
          path: "/administration",
          activePaths: ADMIN_PATHS,
        },
      ]
    : []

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
                    {settings?.app_name || PRODUCT_NAME}
                  </span>
                  {settings?.app_name && settings.app_name !== PRODUCT_NAME && (
                    <span className="truncate text-xs text-muted-foreground">
                      {PRODUCT_NAME}
                    </span>
                  )}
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
        {adminItems.length > 0 && <Main items={adminItems} />}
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
