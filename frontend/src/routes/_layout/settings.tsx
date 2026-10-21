import { useQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { useState } from "react"

import type { ApiKeysPublic } from "@/client"
import { client } from "@/client/client.gen"
import AddApiKey from "@/components/ApiKeys/AddApiKey"
import { ownColumns } from "@/components/ApiKeys/columns"
import { DataTable } from "@/components/Common/DataTable"
import ChangePassword from "@/components/UserSettings/ChangePassword"
import DeleteAccount from "@/components/UserSettings/DeleteAccount"
import UserInformation from "@/components/UserSettings/UserInformation"
import { Button } from "@/components/ui/button"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"

const tabsConfig = [
  { value: "my-profile", title: "My profile", component: UserInformation },
  { value: "password", title: "Password", component: ChangePassword },
  { value: "danger-zone", title: "Danger zone", component: DeleteAccount },
]

export const Route = createFileRoute("/_layout/settings")({
  component: UserSettings,
  head: () => ({
    meta: [
      {
        title: `Settings - ${import.meta.env.VITE_BRAND_NAME || "Apps"}`,
      },
    ],
  }),
})

function UserSettings() {
  const { user: currentUser } = useAuth()
  const [tab, setTab] = useState("my-profile")
  const [page, setPage] = useState(0)
  const pageSize = 20
  const keys = useQuery({
    queryKey: ["own_api_keys", currentUser?.id, page],
    enabled: !!currentUser && tab === "api-keys",
    queryFn: async () => {
      const { data } = await client.get<{ 200: ApiKeysPublic }, unknown, true>({
        url: "/api/v1/users/me/api-keys/",
        query: { skip: page * pageSize, limit: pageSize },
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      })
      return data
    },
  })
  const finalTabs = currentUser?.is_superuser
    ? tabsConfig.slice(0, 3)
    : tabsConfig

  if (!currentUser) {
    return null
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">User Settings</h1>
        <p className="text-muted-foreground">
          Manage your account settings and preferences
        </p>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="h-auto flex-wrap">
          {finalTabs.map((tab) => (
            <TabsTrigger key={tab.value} value={tab.value}>
              {tab.title}
            </TabsTrigger>
          ))}
          <TabsTrigger value="api-keys">API Keys</TabsTrigger>
        </TabsList>
        {finalTabs.map((tab) => (
          <TabsContent key={tab.value} value={tab.value}>
            <tab.component />
          </TabsContent>
        ))}
        <TabsContent value="api-keys" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-xl font-semibold">My API Keys</h2>
              <p className="text-sm text-muted-foreground">
                Manage personal keys for integrations using your account.
              </p>
            </div>
            <AddApiKey own />
          </div>
          {keys.isPending ? (
            <p role="status">Loading API keys…</p>
          ) : keys.isError ? (
            <div role="alert" className="space-y-3">
              <p>Unable to load your API keys.</p>
              <Button
                variant="outline"
                disabled={keys.isFetching}
                onClick={() => keys.refetch()}
              >
                Retry
              </Button>
            </div>
          ) : (
            <>
              <DataTable
                columns={ownColumns}
                data={keys.data.data}
                manualPagination
                emptyMessage="No personal API keys found."
              />
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-sm text-muted-foreground">
                  {keys.data.count} keys · Page {page + 1}
                </p>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    disabled={page === 0 || keys.isFetching}
                    onClick={() => setPage(page - 1)}
                  >
                    Previous
                  </Button>
                  <Button
                    variant="outline"
                    disabled={
                      (page + 1) * pageSize >= keys.data.count ||
                      keys.isFetching
                    }
                    onClick={() => setPage(page + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </>
          )}
        </TabsContent>
      </Tabs>
    </div>
  )
}
