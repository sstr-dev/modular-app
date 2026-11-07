import { createFileRoute, redirect } from "@tanstack/react-router"
import { Database, RefreshCw } from "lucide-react"

import { UsersService } from "@/client"
import { EmptyState } from "@/components/Common/EmptyState"
import { AccessNotice, ErrorNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { NamespacePanel } from "@/components/Datastore/NamespacePanel"
import { NamespaceSidebar } from "@/components/Datastore/NamespaceSidebar"
import { useDatastore } from "@/components/Datastore/useDatastore"
import { Button } from "@/components/ui/button"
import useAuth from "@/hooks/useAuth"
import { getErrorMessage } from "@/utils"

export const Route = createFileRoute("/_layout/datastore")({
  staticData: { breadcrumb: "Datastore" },
  component: Datastore,
  beforeLoad: async () => {
    const { data } = await UsersService.readUserMe()
    if (!data.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Datastore" }],
  }),
})

function Datastore() {
  const { user } = useAuth()
  const allowed = !!user?.is_superuser
  const store = useDatastore(allowed)
  if (!allowed)
    return (
      <AccessNotice>Only superusers can manage the datastore.</AccessNotice>
    )
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={
          <>
            <Database className="size-6" />
            Datastore
          </>
        }
        description="Manage shared data for modules and plugins."
        actions={
          <Button
            variant="outline"
            disabled={store.busy}
            onClick={() => void store.refresh()}
          >
            <RefreshCw className="size-4" />
            Refresh
          </Button>
        }
      />
      {store.manage.isError && (
        <ErrorNotice>{getErrorMessage(store.manage.error)}</ErrorNotice>
      )}
      <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
        <NamespaceSidebar store={store} />
        {store.namespace === null ? (
          <EmptyState
            className="min-h-64"
            icon={Database}
            title="Select or create a namespace."
            description="Its keys and JSON values appear here."
          />
        ) : (
          <NamespacePanel
            key={store.namespace}
            store={store}
            namespace={store.namespace}
          />
        )}
      </div>
    </div>
  )
}
