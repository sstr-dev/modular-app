import {
  BookOpen,
  Briefcase,
  Home,
  KeyRound,
  PanelsTopLeft,
  ScrollText,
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
  if (can("audit:read"))
    adminItems.push({ icon: ScrollText, title: "Logs", path: "/logs" })
  if (can("api_keys:manage"))
    adminItems.push({ icon: KeyRound, title: "API Keys", path: "/keys" })
  if (currentUser?.is_superuser) {
    adminItems.push(
      { icon: BookOpen, title: "API Docs", path: "/api-docs" },
      { icon: PanelsTopLeft, title: "UI Components", path: "/ui-components" },
    )
  }
  const items: Item[] = adminItems.length
    ? [...baseItems, { icon: Users, title: "Admin", items: adminItems }]
    : baseItems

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
