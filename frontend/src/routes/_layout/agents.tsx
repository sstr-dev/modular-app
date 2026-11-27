import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Info, List, Network, Plus, RefreshCw } from "lucide-react"
import { useState } from "react"

import {
  type AgentPublic,
  AgentsService,
  type EnrollmentPublic,
  UsersService,
} from "@/client"
import { agentsListingOptions } from "@/client/@tanstack/react-query.gen"
import { AgentDetails } from "@/components/Agents/AgentDetails"
import { AgentTopology } from "@/components/Agents/AgentTopology"
import { CreateAgentDialog } from "@/components/Agents/CreateAgentDialog"
import { agentKeys } from "@/components/Agents/queryKeys"
import { RegistrationDialog } from "@/components/Agents/RegistrationDialog"
import {
  LinkTargetChip,
  useLinkTargets,
  useRecordAction,
} from "@/components/Assets/Links"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { PageHeader } from "@/components/Common/PageHeader"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { formatTimestamp, handleError } from "@/utils"

export const Route = createFileRoute("/_layout/agents")({
  staticData: { breadcrumb: "Agents" },
  component: Agents,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Agents" }],
  }),
})

const PAGE_SIZE = 20

function Agents() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { showErrorToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const [createOpen, setCreateOpen] = useState(false)
  const [selected, setSelected] = useState<string | null>(null)
  const [registration, setRegistration] = useState<EnrollmentPublic | null>(
    null,
  )
  const [rotateTarget, setRotateTarget] = useState<AgentPublic | null>(null)
  const [view, setView] = useState<"list" | "topology">("list")
  const refresh = () => invalidate(queryClient, agentKeys)
  const listing = useQuery({
    ...agentsListingOptions({
      query: { skip: page * PAGE_SIZE, limit: PAGE_SIZE },
    }),
    enabled: !!user?.is_superuser,
    // The list is hidden behind an open details panel; the panel polls itself.
    refetchInterval: selected ? false : 5000,
  })
  // New and rotated credentials both end in the registration dialog.
  const enrollment = useMutation({
    mutationFn: async (id: string) =>
      (await AgentsService.enrollment({ path: { agent_id: id } })).data,
    gcTime: 0,
    onSuccess: (data) => {
      setRegistration(data)
      setRotateTarget(null)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const assetLinks = useLinkTargets("agent")
  const recordService = useRecordAction("agent")
  const columns: DataTableColumn<AgentPublic>[] = [
    {
      accessorKey: "name",
      header: "Agent",
      cell: ({ row }) => (
        <div>
          <p className="font-medium">{row.original.name}</p>
          <p className="font-mono text-xs text-muted-foreground">
            {row.original.id}
          </p>
          <LinkTargetChip target={assetLinks.get(row.original.id)} />
        </div>
      ),
    },
    { accessorKey: "agent_type", header: "Type" },
    {
      accessorKey: "agent_version",
      header: "Version",
      cell: ({ row }) => row.original.agent_version ?? "–",
    },
    {
      id: "status",
      header: "Status",
      cell: ({ row }) => (
        <Badge variant={row.original.online ? "default" : "outline"}>
          {!row.original.enabled
            ? "Disabled"
            : row.original.online
              ? "Online"
              : "Offline"}
        </Badge>
      ),
    },
    {
      id: "revision",
      header: "Configuration",
      cell: ({ row }) => (
        <span>
          {row.original.applied_revision} / {row.original.config_revision}
          {row.original.config_error
            ? " · Rejected"
            : row.original.applied_revision !== row.original.config_revision
              ? " · Pending"
              : " · Applied"}
        </span>
      ),
    },
    {
      accessorKey: "last_seen_at",
      header: "Last contact",
      cell: ({ row }) =>
        formatTimestamp(row.original.last_seen_at, "Never connected"),
    },
    {
      id: "actions",
      header: () => <span className="sr-only">Actions</span>,
      cell: ({ row }) => (
        <RowActionsMenu
          label={`Actions for ${row.original.name}`}
          actions={[
            {
              label: "Details",
              icon: <Info />,
              onSelect: () => setSelected(row.original.id),
            },
            recordService.action(
              row.original.id,
              row.original.name,
              assetLinks.get(row.original.id),
            ),
          ]}
        />
      ),
    },
  ]
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Agents"
        description="Manage connections, registration and data from your agents."
        actions={
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => void refresh()}>
              <RefreshCw />
              Refresh
            </Button>
            <Button onClick={() => setCreateOpen(true)}>
              <Plus />
              New agent
            </Button>
          </div>
        }
      />
      <fieldset className="inline-flex self-start rounded-md border p-0.5">
        <legend className="sr-only">View</legend>
        {(["list", "topology"] as const).map((mode) => (
          <Button
            key={mode}
            size="sm"
            variant={view === mode ? "secondary" : "ghost"}
            aria-pressed={view === mode}
            onClick={() => setView(mode)}
          >
            {mode === "list" ? <List /> : <Network />}
            {mode === "list" ? "List" : "Topology"}
          </Button>
        ))}
      </fieldset>
      {view === "topology" && <AgentTopology onOpenAgent={setSelected} />}
      <QueryState
        pending={view === "list" && listing.isPending}
        error={view === "list" && listing.isError}
        loadingMessage="Loading agents…"
        skeleton="table"
        errorMessage="Unable to load agents."
        onRetry={() => void listing.refetch()}
      />
      {view === "list" && listing.data && (
        <DataTable
          columns={columns}
          data={listing.data}
          manualPagination
          emptyMessage="No agents yet. Create an agent to connect your first device network."
        />
      )}
      {view === "list" && (
        <Pager
          page={page}
          onPageChange={setPage}
          hasNext={!!listing.data && listing.data.length === PAGE_SIZE}
          busy={listing.isFetching}
        />
      )}
      {createOpen && (
        <CreateAgentDialog
          onClose={() => setCreateOpen(false)}
          onCreated={(agent) => {
            setCreateOpen(false)
            setSelected(agent.id)
            enrollment.mutate(agent.id)
          }}
        />
      )}
      {recordService.dialog}
      {selected && (
        <AgentDetails
          key={selected}
          agentId={selected}
          registering={enrollment.isPending}
          onClose={() => setSelected(null)}
          onRegister={setRotateTarget}
        />
      )}
      <ConfirmDialog
        open={!!rotateTarget}
        onOpenChange={(open) => {
          if (!open) setRotateTarget(null)
        }}
        title="Register agent"
        description={`Create a new registration for ${rotateTarget?.name}? Existing credentials and connections will be revoked.`}
        confirmLabel="Create registration"
        pending={enrollment.isPending}
        onConfirm={() => {
          if (rotateTarget) enrollment.mutate(rotateTarget.id)
        }}
      />
      <RegistrationDialog
        registration={registration}
        onClose={() => {
          setRegistration(null)
          enrollment.reset()
        }}
      />
    </div>
  )
}
