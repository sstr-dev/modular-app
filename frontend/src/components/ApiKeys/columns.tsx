import { EllipsisVertical } from "lucide-react"
import { useState } from "react"
import type { ApiKeyPublic } from "@/client"
import type { DataTableColumn } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { formatTimestamp } from "@/utils"
import DeleteApiKey from "./DeleteApiKey"
import EditApiKey from "./EditApiKey"

function ApiKeyActions({
  apiKey,
  own = false,
}: {
  apiKey: ApiKeyPublic
  own?: boolean
}) {
  const [open, setOpen] = useState(false)
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          aria-label={`Actions for ${apiKey.name || apiKey.prefix}`}
        >
          <EllipsisVertical />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {!own && (
          <EditApiKey apiKey={apiKey} onSuccess={() => setOpen(false)} />
        )}
        <DeleteApiKey
          apiKey={apiKey}
          own={own}
          onSuccess={() => setOpen(false)}
        />
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export const columns: DataTableColumn<ApiKeyPublic>[] = [
  {
    accessorKey: "name",
    header: "Name",
    cell: ({ row }) => row.original.name || "(unnamed)",
  },
  {
    accessorKey: "role",
    header: "Role",
    cell: ({ row }) => (
      <Badge
        variant={row.original.role === "read_only" ? "secondary" : "outline"}
      >
        {row.original.role === "read_only" ? "Read-only" : "Read-write"}
      </Badge>
    ),
  },
  {
    accessorKey: "is_active",
    header: "Status",
    cell: ({ row }) =>
      row.original.is_active === false ? "Inactive" : "Active",
  },
  {
    accessorKey: "allowed_ips",
    header: "Allowed IPs",
    cell: ({ row }) => (
      <code className="block max-w-xs whitespace-normal break-all">
        {row.original.allowed_ips || "0.0.0.0/0"}
      </code>
    ),
  },
  {
    accessorKey: "prefix",
    header: "Prefix",
    cell: ({ row }) => <code>{row.original.prefix}…</code>,
  },
  {
    accessorKey: "created_at",
    header: "Created",
    cell: ({ row }) => formatTimestamp(row.original.created_at),
  },
  {
    accessorKey: "expires_at",
    header: "Expires",
    cell: ({ row }) => formatTimestamp(row.original.expires_at, "Never"),
  },
  {
    accessorKey: "last_used_at",
    header: "Last Used",
    cell: ({ row }) => formatTimestamp(row.original.last_used_at, "Never"),
  },
  {
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => <ApiKeyActions apiKey={row.original} />,
  },
]

export const ownColumns: DataTableColumn<ApiKeyPublic>[] = columns.map(
  (column) =>
    column.id === "actions"
      ? {
          ...column,
          cell: ({ row }) => <ApiKeyActions apiKey={row.original} own />,
        }
      : column,
)
