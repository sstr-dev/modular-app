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
import useAuth from "@/hooks/useAuth"

function getUsersQueryOptions() {
  return {
    queryFn: async () =>
      (await UsersService.readUsers({ query: { skip: 0, limit: 100 } })).data,
    queryKey: ["users"],
  }
}

export const Route = createFileRoute("/_layout/admin")({
  component: Admin,
  validateSearch: (
    search: Record<string, unknown>,
  ): { tab: "users" | "roles" | "permissions" } => ({
    tab:
      search.tab === "roles" || search.tab === "permissions"
        ? search.tab
        : "users",
  }),
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) {
      throw redirect({
        to: "/",
      })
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
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Administration</h1>
        <p className="text-muted-foreground">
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
          <TabsTrigger value="users">Users</TabsTrigger>
          <TabsTrigger value="roles">Roles</TabsTrigger>
          <TabsTrigger value="permissions">Permissions</TabsTrigger>
        </TabsList>
        <TabsContent value="users" className="space-y-4">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-xl font-semibold">Users</h2>
            <AddUser />
          </div>
          <UsersTable />
        </TabsContent>
        <TabsContent value="roles">
          <RbacManagement resource="roles" />
        </TabsContent>
        <TabsContent value="permissions">
          <RbacManagement resource="permissions" />
        </TabsContent>
      </Tabs>
    </div>
  )
}
