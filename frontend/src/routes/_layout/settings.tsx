import { useQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { useEffect, useState } from "react"

import { apiKeysReadOwnApiKeysOptions } from "@/client/@tanstack/react-query.gen"
import AddApiKey from "@/components/ApiKeys/AddApiKey"
import { ownColumns } from "@/components/ApiKeys/columns"
import { DataTable } from "@/components/Common/DataTable"
import { ErrorNotice } from "@/components/Common/Notice"
import { Pager } from "@/components/Common/Pager"
import { LoadingState } from "@/components/Common/QueryState"
import AppearanceSettings from "@/components/UserSettings/AppearanceSettings"
import ChangePassword from "@/components/UserSettings/ChangePassword"
import DeleteAccount from "@/components/UserSettings/DeleteAccount"
import OIDCIdentities from "@/components/UserSettings/OIDCIdentities"
import UserInformation from "@/components/UserSettings/UserInformation"
import UserSessions from "@/components/UserSettings/UserSessions"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"

const tabsConfig = [
  { value: "my-profile", title: "My profile", component: UserInformation },
  { value: "password", title: "Password", component: ChangePassword },
  { value: "appearance", title: "Appearance", component: AppearanceSettings },
  { value: "sessions", title: "Sessions", component: UserSessions },
  { value: "oidc", title: "OIDC accounts", component: OIDCIdentities },

  { value: "api-keys", title: "API keys", component: null },
  { value: "danger-zone", title: "Danger zone", component: DeleteAccount },
]

export const Route = createFileRoute("/_layout/settings")({
  staticData: { breadcrumb: "Settings" },
  component: UserSettings,
  validateSearch: (search: Record<string, unknown>): { tab?: string } => ({
    tab: tabsConfig.some((tab) => tab.value === search.tab)
      ? String(search.tab)
      : "my-profile",
  }),
  head: () => ({
    meta: [
      {
        title: "Settings",
      },
    ],
  }),
})

function UserSettings() {
  const { user: currentUser, can } = useAuth()
  const canReadKeys = can("user_api_keys:read_own")
  const canCreateKeys = can("user_api_keys:create_own")
  const canDeleteKeys = can("user_api_keys:delete_own")
  const canManageKeys =
    !currentUser?.is_service_account &&
    (canReadKeys || canCreateKeys || canDeleteKeys)
  const { tab = "my-profile" } = Route.useSearch()
  const navigate = Route.useNavigate()
  const [page, setPage] = useState(0)
  const pageSize = 20
  const keys = useQuery({
    ...apiKeysReadOwnApiKeysOptions({
      query: { skip: page * pageSize, limit: pageSize },
    }),
    enabled: canManageKeys && canReadKeys && tab === "api-keys",
  })
  const finalTabs = tabsConfig.filter((entry) =>
    entry.value === "oidc"
      ? !currentUser?.is_service_account
      : entry.value === "api-keys"
        ? canManageKeys
        : entry.value === "danger-zone"
          ? !currentUser?.is_superuser
          : true,
  )
  const activeTab = finalTabs.some((entry) => entry.value === tab)
    ? tab
    : "my-profile"
  useEffect(() => {
    if (currentUser && tab !== activeTab) {
      void navigate({
        search: (previous) => ({ ...previous, tab: activeTab }),
        replace: true,
      })
    }
  }, [currentUser, tab, activeTab, navigate])

  if (!currentUser) {
    return null
  }

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 data-page-title className="text-xl font-semibold tracking-tight">
          User Settings
        </h1>
        <p data-page-description className="text-sm text-muted-foreground">
          Manage your account settings and preferences
        </p>
      </div>

      <Tabs
        value={activeTab}
        onValueChange={(value) => {
          void navigate({ search: (previous) => ({ ...previous, tab: value }) })
        }}
      >
        <TabsList className="h-auto flex-wrap">
          {finalTabs.map((tab) => (
            <TabsTrigger key={tab.value} value={tab.value}>
              {tab.title}
            </TabsTrigger>
          ))}
        </TabsList>
        {finalTabs
          .filter((tab) => tab.component)
          .map((tab) => (
            <TabsContent key={tab.value} value={tab.value}>
              {tab.component && <tab.component />}
            </TabsContent>
          ))}
        {canManageKeys && (
          <TabsContent value="api-keys" className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold">My API Keys</h2>
                <p className="text-sm text-muted-foreground">
                  Manage personal keys for integrations using your account.
                </p>
              </div>
              {canCreateKeys && <AddApiKey own />}
            </div>
            {!canReadKeys ? (
              <p className="text-sm text-muted-foreground">
                You do not have permission to view existing keys.
              </p>
            ) : keys.isPending ? (
              <LoadingState message="Loading API keys…" shape="table" />
            ) : keys.isError ? (
              <ErrorNotice onRetry={() => keys.refetch()}>
                Unable to load your API keys.
              </ErrorNotice>
            ) : (
              <>
                <DataTable
                  columns={
                    canDeleteKeys
                      ? ownColumns
                      : ownColumns.filter((column) => column.id !== "actions")
                  }
                  data={keys.data.data}
                  manualPagination
                  emptyMessage="No personal API keys found."
                />
                <Pager
                  page={page}
                  onPageChange={setPage}
                  count={keys.data.count}
                  pageSize={pageSize}
                  noun="keys"
                  busy={keys.isFetching}
                />
              </>
            )}
          </TabsContent>
        )}
      </Tabs>
    </div>
  )
}
