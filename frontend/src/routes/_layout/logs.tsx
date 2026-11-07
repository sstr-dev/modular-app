import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { type ComponentProps, Suspense } from "react"
import { type LogPublic, UsersService } from "@/client"
import { logsReadLogsOptions } from "@/client/@tanstack/react-query.gen"
import type { DataTableColumn } from "@/components/Common/DataTable"
import { DataTable } from "@/components/Common/DataTable"
import { LoadingState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { hasPermission } from "@/hooks/useAuth"
import { formatTimestamp } from "@/utils"

type BadgeVariant = NonNullable<ComponentProps<typeof Badge>["variant"]>

const severityVariants: Record<string, BadgeVariant> = {
  INFO: "info",
  WARNING: "warning",
  ERROR: "danger",
}

function actionVariant(action: string): BadgeVariant {
  if (action.startsWith("create")) return "success"
  if (action.startsWith("delete")) return "danger"
  if (action.startsWith("update") || action.startsWith("edit")) return "info"
  if (action.startsWith("login") || action.startsWith("logout")) return "brand"
  return "secondary"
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
      <Badge variant={severityVariants[row.original.severity] ?? "secondary"}>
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
      <Badge variant={actionVariant(row.original.action)}>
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
    meta: [{ title: "Logs" }],
  }),
})

function LogsTable() {
  const { data: logs } = useSuspenseQuery({
    ...logsReadLogsOptions({ query: { skip: 0, limit: 100 } }),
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
      <Suspense
        fallback={
          <LoadingState message="Loading logs…" shape="table" rows={8} />
        }
      >
        <LogsTable />
      </Suspense>
    </div>
  )
}
