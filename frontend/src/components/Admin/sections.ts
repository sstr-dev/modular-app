import {
  Blocks,
  Bot,
  Briefcase,
  CircleFadingArrowUp,
  Database,
  FileCode,
  Fingerprint,
  KeyRound,
  type LucideIcon,
  PrinterCheck,
  Puzzle,
  RadioTower,
  ScrollText,
  Server,
  Settings,
  Shield,
  ShieldCheck,
  Spool,
  Users,
} from "lucide-react"
import useAuth from "@/hooks/useAuth"

export type AdminItem = {
  icon: LucideIcon
  title: string
  description: string
  path: string
  search?: Record<string, string>
}

export type AdminSection = { label: string; items: AdminItem[] }

/** Paths shown under Administration (sidebar highlight and breadcrumb). */
export const ADMIN_PATHS = [
  "/admin",
  "/oidc",
  "/keys",
  "/app-settings",
  "/apps",
  "/plugins",
  "/workers",
  "/agents",
  "/devices",
  "/jobs",
  "/printers",
  "/filaments",
  "/datastore",
  "/logs",
  "/api-docs",
]

/** Administration areas the current user may open, grouped; empty sections omitted. */
export function useAdminSections(): AdminSection[] {
  const { user, can } = useAuth()
  const superuser = !!user?.is_superuser
  const when = (allowed: boolean, ...items: AdminItem[]) =>
    allowed ? items : []

  const sections: AdminSection[] = [
    {
      label: "Access",
      items: [
        ...when(superuser, {
          icon: Users,
          title: "Users",
          description: "User accounts, activation and superusers",
          path: "/admin",
          search: { tab: "users" },
        }),
        ...when(
          can("admin:rbac_manage"),
          {
            icon: Shield,
            title: "Roles",
            description: "Roles and the permissions they grant",
            path: "/admin",
            search: { tab: "roles" },
          },
          {
            icon: ShieldCheck,
            title: "Permissions",
            description: "Permission keys and categories",
            path: "/admin",
            search: { tab: "permissions" },
          },
        ),
        ...when(can("oidc:read"), {
          icon: Fingerprint,
          title: "OIDC / SSO",
          description: "OpenID Connect providers and single sign-on",
          path: "/oidc",
        }),
        ...when(can("api_keys:manage"), {
          icon: KeyRound,
          title: "API Keys",
          description: "Keys for scripts and service accounts",
          path: "/keys",
        }),
      ],
    },
    {
      label: "Printers",
      items: when(
        superuser,
        {
          icon: PrinterCheck,
          title: "Printer management",
          description: "Printer inventory, connections, CSV import and backup",
          path: "/printers",
        },
        {
          icon: Spool,
          title: "Filament library",
          description: "Materials, colors and the spool inventory",
          path: "/filaments",
        },
      ),
    },
    {
      label: "System",
      items: [
        ...when(superuser, {
          icon: Settings,
          title: "App settings",
          description: "Application name, login and global options",
          path: "/app-settings",
        }),
        ...when(can("apps:read") && can("apps:manage"), {
          icon: Blocks,
          title: "App management",
          description: "Register, upload and configure apps",
          path: "/apps",
        }),
        ...when(
          superuser,
          {
            icon: Puzzle,
            title: "Plugins",
            description: "Install, configure and start plugins",
            path: "/plugins",
          },
          {
            icon: Bot,
            title: "Agents",
            description: "Remote agents, their modules and assigned printers",
            path: "/agents",
          },
          {
            icon: RadioTower,
            title: "Devices",
            description: "Spool stations and other LAN devices, pairing codes",
            path: "/devices",
            search: { tab: "devices" },
          },
          {
            icon: CircleFadingArrowUp,
            title: "Device firmware",
            description: "Firmware files for over-the-air updates",
            path: "/devices",
            search: { tab: "firmware" },
          },
          {
            icon: Server,
            title: "Workers",
            description: "Background workers and their tasks",
            path: "/workers",
          },
          {
            icon: Briefcase,
            title: "Jobs",
            description: "Jobs, schedules and event rules",
            path: "/jobs",
          },
          {
            icon: Database,
            title: "Datastore",
            description: "Key-value namespaces used by apps",
            path: "/datastore",
          },
        ),
        ...when(can("audit:read"), {
          icon: ScrollText,
          title: "Logs",
          description: "Audit and application logs",
          path: "/logs",
        }),
        ...when(superuser, {
          icon: FileCode,
          title: "API Docs",
          description: "Interactive OpenAPI documentation",
          path: "/api-docs",
        }),
      ],
    },
  ]
  return sections.filter((section) => section.items.length > 0)
}
