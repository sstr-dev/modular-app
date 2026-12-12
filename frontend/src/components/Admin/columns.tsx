import type { UserWithRolesPublic } from "@/client"
import type { DataTableColumn } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"
import { UserActionsMenu } from "./UserActionsMenu"

export type UserTableData = UserWithRolesPublic & {
  isCurrentUser: boolean
}

export const columns: DataTableColumn<UserTableData>[] = [
  {
    accessorKey: "full_name",
    header: "Full Name",
    cell: ({ row }) => {
      const fullName = row.original.full_name
      return (
        <div className="flex items-center gap-2">
          <span
            className={cn("font-medium", !fullName && "text-muted-foreground")}
          >
            {fullName || "N/A"}
          </span>
          {row.original.isCurrentUser && (
            <Badge variant="outline" className="text-xs">
              You
            </Badge>
          )}
        </div>
      )
    },
  },
  {
    accessorKey: "email",
    header: "Email",
    cell: ({ row }) => (
      <span className="text-muted-foreground">{row.original.email}</span>
    ),
  },
  {
    id: "roles",
    header: "Roles",
    accessorFn: (user) =>
      [
        ...user.roles.map((role) => role.name),
        ...(user.oidc_roles ?? []).map(
          (role) => `${role.name} OIDC ${role.provider_slug}`,
        ),
      ].join(", "),
    cell: ({ row }) => (
      <div className="flex flex-wrap gap-1">
        {row.original.roles.length ? (
          row.original.roles.map((role) => (
            <Badge
              key={role.id}
              variant="secondary"
              title={role.description || role.key}
            >
              {role.name}
            </Badge>
          ))
        ) : !row.original.oidc_roles?.length ? (
          <span className="text-muted-foreground">No roles assigned</span>
        ) : null}
        {(row.original.oidc_roles ?? []).map((role) => (
          <Badge key={`oidc-${role.provider_id}-${role.id}`} variant="outline">
            {role.name} · OIDC: {role.provider_slug} · Automatic
            {!role.provider_enabled && " · Inactive"}
          </Badge>
        ))}
      </div>
    ),
  },
  {
    accessorKey: "is_superuser",
    header: "Superuser",
    cell: ({ row }) => (
      <Badge variant={row.original.is_superuser ? "default" : "secondary"}>
        {row.original.is_superuser ? "Yes" : "No"}
      </Badge>
    ),
  },
  {
    accessorKey: "is_active",
    header: "Status",
    cell: ({ row }) => (
      <div className="flex items-center gap-2">
        <span
          className={cn(
            "size-2 rounded-full",
            row.original.is_active ? "bg-success" : "bg-muted-foreground/50",
          )}
        />
        <span className={row.original.is_active ? "" : "text-muted-foreground"}>
          {row.original.is_active ? "Active" : "Inactive"}
        </span>
      </div>
    ),
  },
  {
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <div className="flex justify-end">
        <UserActionsMenu user={row.original} />
      </div>
    ),
  },
]
