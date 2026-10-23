import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Suspense } from "react"
import { type LogPublic, LogsService, UsersService } from "@/client"
import type { DataTableColumn } from "@/components/Common/DataTable"
import { DataTable } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
import { hasPermission } from "@/hooks/useAuth"
import { formatTimestamp } from "@/utils"

const colors = {
  blue: "bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-200",
  orange:
    "bg-orange-100 text-orange-800 dark:bg-orange-900/40 dark:text-orange-200",
  red: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200",
  green: "bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-200",
  purple:
    "bg-purple-100 text-purple-800 dark:bg-purple-900/40 dark:text-purple-200",
  teal: "bg-teal-100 text-teal-800 dark:bg-teal-900/40 dark:text-teal-200",
  gray: "bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-200",
}

const severityColors: Record<string, string> = {
  INFO: colors.blue,
  WARNING: colors.orange,
  ERROR: colors.red,
}

function actionColor(action: string): string {
  if (action.startsWith("create")) return colors.green
  if (action.startsWith("delete")) return colors.red
  if (action.startsWith("update") || action.startsWith("edit"))
    return colors.blue
  if (action.startsWith("sync") || action.includes("metadata"))
    return colors.purple
  if (action.startsWith("login") || action.startsWith("logout"))
    return colors.teal
  return colors.gray
}

const columns: DataTableColumn<LogPublic>[] = [
  { accessorKey: "id", header: "ID" },
  {
    accessorKey: "timestamp",
    header: "Timestamp",
    cell: ({ row }) => formatTimestamp(row.original.timestamp),
  },
  {
    accessorKey: "severity",
    header: "Severity",
    cell: ({ row }) => (
      <Badge
        variant="secondary"
        className={severityColors[row.original.severity] ?? colors.gray}
      >
        {row.original.severity}
      </Badge>
    ),
  },
  { accessorKey: "username", header: "User" },
  { accessorKey: "client_ip", header: "Client IP" },
  {
    accessorKey: "action",
    header: "Action",
    cell: ({ row }) => (
      <Badge variant="secondary" className={actionColor(row.original.action)}>
        {row.original.action}
      </Badge>
    ),
  },
  {
    accessorKey: "message",
    header: "Message",
    cell: ({ row }) => (
      <span className="block max-w-lg whitespace-pre-wrap break-words">
        {row.original.message || "—"}
      </span>
    ),
  },
]

export const Route = createFileRoute("/_layout/logs")({
  staticData: { breadcrumb: "Logs" },
  component: Logs,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!hasPermission(user, "audit:read")) {
      throw redirect({ to: "/" })
    }
  },
  head: () => ({
    meta: [{ title: `Logs - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` }],
  }),
})

function LogsTable() {
  const { data: logs } = useSuspenseQuery({
    queryKey: ["logs"],
    queryFn: async () =>
      (await LogsService.readLogs({ query: { skip: 0, limit: 100 } })).data,
  })

  return (
    <div className="flex flex-col gap-4">
      {logs.count > logs.data.length && (
        <p className="text-sm text-muted-foreground">
          Showing the latest {logs.data.length} of {logs.count} events.
        </p>
      )}
      <DataTable columns={columns} data={logs.data} />
    </div>
  )
}

function Logs() {
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 data-page-title className="text-xl font-semibold tracking-tight">
          Logs
        </h1>
        <p data-page-description className="text-sm text-muted-foreground">
          Review recent audit events
        </p>
      </div>
      <Suspense fallback={<p role="status">Loading logs…</p>}>
        <LogsTable />
      </Suspense>
    </div>
  )
}
