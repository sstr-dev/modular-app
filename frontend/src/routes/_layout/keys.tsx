import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Suspense } from "react"

import { ApiKeysService, UsersService } from "@/client"
import AddApiKey from "@/components/ApiKeys/AddApiKey"
import { columns } from "@/components/ApiKeys/columns"
import { IntegrationGuide } from "@/components/ApiKeys/IntegrationGuide"
import { DataTable } from "@/components/Common/DataTable"

export const Route = createFileRoute("/_layout/keys")({
  component: ApiKeys,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [
      { title: `API Keys - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` },
    ],
  }),
})

function ApiKeysTable() {
  const { data: keys } = useSuspenseQuery({
    queryKey: ["api_keys"],
    queryFn: async () =>
      (await ApiKeysService.readApiKeys({ query: { skip: 0, limit: 200 } }))
        .data,
  })
  return (
    <div className="flex flex-col gap-4">
      {keys.count > keys.data.length && (
        <p className="text-sm text-muted-foreground">
          Showing {keys.data.length} of {keys.count} keys.
        </p>
      )}
      <DataTable columns={columns} data={keys.data} />
    </div>
  )
}

function ApiKeys() {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">API Keys</h1>
          <p className="text-muted-foreground">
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
