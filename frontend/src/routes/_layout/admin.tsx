import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Suspense } from "react"

import { UsersService } from "@/client"
import AddUser from "@/components/Admin/AddUser"
import { columns, type UserTableData } from "@/components/Admin/columns"
import RbacManagement from "@/components/Admin/RbacManagement"
import { DataTable } from "@/components/Common/DataTable"
import PendingUsers from "@/components/Pending/PendingUsers"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth, { hasPermission } from "@/hooks/useAuth"

function getUsersQueryOptions() {
  return {
    queryFn: async () =>
      (await UsersService.readUsers({ query: { skip: 0, limit: 100 } })).data,
    queryKey: ["users"],
  }
}

export const Route = createFileRoute("/_layout/admin")({
  staticData: { breadcrumb: "Administration" },
  component: Admin,
  validateSearch: (
    search: Record<string, unknown>,
  ): { tab: "users" | "roles" | "permissions" } => ({
    tab:
      search.tab === "roles" || search.tab === "permissions"
        ? search.tab
        : "users",
  }),
  beforeLoad: async ({ search }) => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser && !hasPermission(user, "admin:rbac_manage")) {
      throw redirect({
        to: "/",
      })
    }
    if (search.tab === "users" && !user.is_superuser) {
      throw redirect({ to: "/admin", search: { tab: "roles" } })
    }
  },
  head: () => ({
    meta: [
      {
        title: `Admin - ${import.meta.env.VITE_BRAND_NAME || "Apps"}`,
      },
    ],
  }),
})

function UsersTableContent() {
  const { user: currentUser } = useAuth()
  const { data: users } = useSuspenseQuery(getUsersQueryOptions())

  const tableData: UserTableData[] = users.data
    .filter((user) => !user.is_service_account)
    .map((user) => ({
      ...user,
      isCurrentUser: currentUser?.id === user.id,
    }))

  return <DataTable columns={columns} data={tableData} />
}

function UsersTable() {
  return (
    <Suspense fallback={<PendingUsers />}>
      <UsersTableContent />
    </Suspense>
  )
}

function Admin() {
  const { tab } = Route.useSearch()
  const navigate = Route.useNavigate()
  const { user, can } = useAuth()
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 data-page-title className="text-xl font-semibold tracking-tight">
          Administration
        </h1>
        <p data-page-description className="text-sm text-muted-foreground">
          Manage users, roles and permissions
        </p>
      </div>
      <Tabs
        value={tab}
        onValueChange={(value) => {
          if (
            value === "users" ||
            value === "roles" ||
            value === "permissions"
          ) {
            void navigate({ search: { tab: value } })
          }
        }}
        className="gap-6"
      >
        <TabsList aria-label="Administration sections">
          {user?.is_superuser && <TabsTrigger value="users">Users</TabsTrigger>}
          {can("admin:rbac_manage") && (
            <TabsTrigger value="roles">Roles</TabsTrigger>
          )}
          {can("admin:rbac_manage") && (
            <TabsTrigger value="permissions">Permissions</TabsTrigger>
          )}
        </TabsList>
        {user?.is_superuser && (
          <TabsContent value="users" className="space-y-4">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-xl font-semibold">Users</h2>
              <AddUser />
            </div>
            <UsersTable />
          </TabsContent>
        )}
        {can("admin:rbac_manage") && (
          <TabsContent value="roles">
            <RbacManagement resource="roles" />
          </TabsContent>
        )}
        {can("admin:rbac_manage") && (
          <TabsContent value="permissions">
            <RbacManagement resource="permissions" />
          </TabsContent>
        )}
      </Tabs>
    </div>
  )
}
