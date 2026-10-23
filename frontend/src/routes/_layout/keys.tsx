import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Suspense, useState } from "react"
import {
  type ApiKeyPublic,
  ApiKeysService,
  type UserPublic,
  UsersService,
} from "@/client"
import AddApiKey from "@/components/ApiKeys/AddApiKey"
import { columns } from "@/components/ApiKeys/columns"
import { IntegrationGuide } from "@/components/ApiKeys/IntegrationGuide"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { hasPermission } from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/keys")({
  staticData: { breadcrumb: "API Keys" },
  component: ApiKeys,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!hasPermission(user, "api_keys:manage")) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [
      { title: `API Keys - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` },
    ],
  }),
})

function ApiKeysTable() {
  const [filter, setFilter] = useState("all")
  const { data: keys } = useSuspenseQuery({
    queryKey: ["api_keys", "all"],
    queryFn: async () => {
      const keys: ApiKeyPublic[] = []
      let count = 0
      do {
        const { data } = await ApiKeysService.readApiKeys({
          query: { skip: keys.length, limit: 200 },
        })
        keys.push(...data.data)
        count = data.count
        if (data.data.length === 0) break
      } while (keys.length < count)
      return keys
    },
  })
  const { data: users } = useSuspenseQuery({
    queryKey: ["users", "api_key_owners"],
    queryFn: async () => {
      const users: UserPublic[] = []
      let count = 0
      do {
        const { data } = await UsersService.readUsers({
          query: { skip: users.length, limit: 200 },
        })
        users.push(...data.data)
        count = data.count
        if (data.data.length === 0) break
      } while (users.length < count)
      return users
    },
  })
  const owners = new Map(users.map((user) => [user.id, user]))
  const filteredKeys = keys.filter((key) => {
    const owner = owners.get(key.user_id)
    return (
      filter === "all" ||
      (owner &&
        (filter === "system"
          ? owner.is_service_account
          : !owner.is_service_account))
    )
  })
  const adminColumns: DataTableColumn<ApiKeyPublic>[] = [
    columns[0],
    {
      id: "owner",
      header: "User",
      accessorFn: (key) => owners.get(key.user_id)?.email ?? key.user_id,
      cell: ({ row }) => {
        const owner = owners.get(row.original.user_id)
        return owner ? (
          <div className="min-w-0">
            {owner.full_name && (
              <span className="block">{owner.full_name}</span>
            )}
            <span className="block break-all text-sm text-muted-foreground">
              {owner.email}
            </span>
          </div>
        ) : (
          <span className="text-muted-foreground">Unknown user</span>
        )
      },
    },
    {
      id: "type",
      header: "Type",
      accessorFn: (key) => {
        const owner = owners.get(key.user_id)
        return owner
          ? owner.is_service_account
            ? "System"
            : "User"
          : "Unknown"
      },
      cell: ({ row }) => {
        const owner = owners.get(row.original.user_id)
        return (
          <Badge variant="secondary">
            {owner ? (owner.is_service_account ? "System" : "User") : "Unknown"}
          </Badge>
        )
      },
    },
    ...columns.slice(1),
  ]
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Select value={filter} onValueChange={setFilter}>
          <SelectTrigger aria-label="Filter API keys by type" className="w-48">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All keys</SelectItem>
            <SelectItem value="system">System keys</SelectItem>
            <SelectItem value="user">User keys</SelectItem>
          </SelectContent>
        </Select>
        <p className="text-sm text-muted-foreground">
          {filteredKeys.length} of {keys.length} keys
        </p>
      </div>
      <DataTable
        key={filter}
        columns={adminColumns}
        data={filteredKeys}
        emptyMessage="No API keys match this filter."
      />
    </div>
  )
}

function ApiKeys() {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 data-page-title className="text-xl font-semibold tracking-tight">
            API Keys
          </h1>
          <p data-page-description className="text-sm text-muted-foreground">
            Manage access for integrations and service accounts
          </p>
        </div>
        <AddApiKey />
      </div>
      <Suspense fallback={<p role="status">Loading API keys…</p>}>
        <ApiKeysTable />
      </Suspense>
      <IntegrationGuide />
    </div>
  )
}
