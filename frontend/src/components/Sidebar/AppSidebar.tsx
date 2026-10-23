import {
  AppWindow,
  BookOpen,
  Briefcase,
  Home,
  KeyRound,
  PanelsTopLeft,
  ScrollText,
  Server,
  Shield,
  ShieldCheck,
  Users,
} from "lucide-react"

import { SidebarAppearance } from "@/components/Common/Appearance"
import { Logo } from "@/components/Common/Logo"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
} from "@/components/ui/sidebar"
import useAppsMenu from "@/hooks/useAppsMenu"
import useAuth from "@/hooks/useAuth"
import { type Item, Main } from "./Main"
import { User } from "./User"

const baseItems: Item[] = [
  { icon: Home, title: "Dashboard", path: "/" },
  { icon: Briefcase, title: "Items", path: "/items" },
  //{ icon: Settings, title: "User Settings", path: "/settings" },
]

export function AppSidebar() {
  const { user: currentUser, can } = useAuth()
  const appMenu = useAppsMenu()

  const adminItems: NonNullable<Item["items"]> = []
  if (currentUser?.is_superuser) {
    adminItems.push({
      icon: Users,
      title: "Users",
      path: "/admin",
      search: { tab: "users" },
    })
  }
  if (can("admin:rbac_manage")) {
    adminItems.push(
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
  }
  if (can("apps:read") && can("apps:manage"))
    adminItems.push({ icon: AppWindow, title: "Apps", path: "/apps" })
  if (can("audit:read"))
    adminItems.push({ icon: ScrollText, title: "Logs", path: "/logs" })
  if (can("api_keys:manage"))
    adminItems.push({ icon: KeyRound, title: "API Keys", path: "/keys" })
  if (currentUser?.is_superuser) {
    adminItems.push(
      { icon: Server, title: "Workers", path: "/workers" },
      { icon: BookOpen, title: "API Docs", path: "/api-docs" },
      { icon: PanelsTopLeft, title: "UI Components", path: "/ui-components" },
    )
  }
  const items: Item[] = [...baseItems]
  if (can("notes:read"))
    items.push({ icon: BookOpen, title: "Notes", path: "/notes" })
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
  if (adminItems.length)
    items.push({ icon: Users, title: "Admin", items: adminItems })

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="group-data-[collapsible=icon]:items-center">
        <Logo variant="responsive" />
      </SidebarHeader>
      <SidebarContent>
        <Main items={items} />
      </SidebarContent>
      <SidebarFooter>
        <SidebarAppearance />
        <User user={currentUser} />
      </SidebarFooter>
    </Sidebar>
  )
}

export default AppSidebar
