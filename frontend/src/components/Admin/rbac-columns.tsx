import type { PermissionPublic, RolePublic } from "@/client"
import type { DataTableColumn } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
import { RbacActionsMenu } from "./RbacActionsMenu"

export type RbacResource = "roles" | "permissions"
export type RbacRecord = RolePublic | PermissionPublic

export function getRbacColumns({
  resource,
  onEdit,
  onDelete,
}: {
  resource: RbacResource
  onEdit: (record: RbacRecord) => void
  onDelete: (record: RbacRecord) => void
}): DataTableColumn<RbacRecord>[] {
  return [
    {
      accessorKey: "key",
      header: "Key",
      cell: ({ row }) => (
        <span className="font-mono text-sm">{row.original.key}</span>
      ),
    },
    {
      id: "nameOrCategory",
      header: resource === "roles" ? "Name" : "Category",
      cell: ({ row }) =>
        "name" in row.original
          ? row.original.name
          : (row.original as PermissionPublic).category || "—",
    },
    {
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) => (
        <span className="block max-w-sm whitespace-normal break-words text-muted-foreground">
          {row.original.description || "—"}
        </span>
      ),
    },
    {
      accessorKey: "is_system",
      header: "Type",
      cell: ({ row }) => (
        <Badge variant={row.original.is_system ? "secondary" : "outline"}>
          {row.original.is_system ? "System" : "Custom"}
        </Badge>
      ),
    },
    {
      id: "actions",
      header: () => <div className="text-right">Actions</div>,
      cell: ({ row }) => (
        <div className="flex justify-end">
          <RbacActionsMenu
            record={row.original}
            onEdit={onEdit}
            onDelete={onDelete}
          />
        </div>
      ),
    },
  ]
}
