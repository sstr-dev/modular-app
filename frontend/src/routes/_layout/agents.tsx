import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Download, Pause, Play, Plus, RefreshCw } from "lucide-react"
import { useId, useState } from "react"

import { UsersService } from "@/client"
import { client } from "@/client/client.gen"
import { PrinterAssignments } from "@/components/Agents/PrinterAssignments"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { DetailPanel, LiveFeedback } from "@/components/Common/DetailPanel"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { Textarea } from "@/components/ui/textarea"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { formatTimestamp, handleError } from "@/utils"

type Agent = {
  id: string
  name: string
  agent_type: string
  enabled: boolean
  online: boolean
  config_revision: number
  applied_revision: number
  config_error: string | null
  last_seen_at: string | null
  capabilities: Record<string, string[]>
  configuration: Record<string, unknown> & {
    instances?: {
      id: string
      plugin: string
      config?: Record<string, unknown>
      enabled?: boolean
    }[]
    devices?: { id: string }[]
  }
}
type Enrollment = {
  agent_id: string
  enrollment_token: string
  expires_at: string
}
type Transmission = {
  id: string
  type: string
  topic: string
  state: string
  payload: Record<string, unknown>
  result: Record<string, unknown> | null
  created_at: string
}

async function agentApi<T>(
  path: string,
  method: "GET" | "POST" | "PATCH" | "PUT" = "GET",
  body?: unknown,
  signal?: AbortSignal,
) {
  const response = await client.request<{ 200: T }, unknown, true>({
    url: `/api/v1/agents${path}`,
    method,
    body,
    throwOnError: true,
    responseType: "json",
    signal,
    security: [{ scheme: "bearer", type: "http" }],
    headers: body ? { "Content-Type": "application/json" } : undefined,
  })
  return response.data
}

export const Route = createFileRoute("/_layout/agents")({
  staticData: { breadcrumb: "Agents" },
  component: Agents,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: `Agents - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` }],
  }),
})

function Agents() {
  const { user } = useAuth()
  const cache = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const formId = useId()
  const [page, setPage] = useState(0)
  const [showTelemetry, setShowTelemetry] = useState(false)
  const [paused, setPaused] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [name, setName] = useState("")
  const [agentType, setAgentType] = useState("generic")
  const [selected, setSelected] = useState<string | null>(null)
  const [registration, setRegistration] = useState<Enrollment | null>(null)
  const [rotateTarget, setRotateTarget] = useState<Agent | null>(null)
  const allowed = !!user?.is_superuser
  const refresh = () =>
    cache.invalidateQueries({ queryKey: ["agents", user?.id] })
  const listing = useQuery({
    queryKey: ["agents", user?.id, "list", page],
    queryFn: ({ signal }) =>
      agentApi<Agent[]>(
        `/?skip=${page * 20}&limit=20`,
        "GET",
        undefined,
        signal,
      ),
    enabled: allowed && !paused,
    refetchInterval: paused ? false : 5000,
  })
  const detail = useQuery({
    queryKey: ["agents", user?.id, "detail", selected],
    queryFn: ({ signal }) =>
      agentApi<Agent>(`/${selected}`, "GET", undefined, signal),
    enabled: allowed && !!selected && !paused,
    refetchInterval: paused ? false : 5000,
  })
  const messages = useQuery({
    queryKey: ["agents", user?.id, "messages", selected],
    queryFn: ({ signal }) =>
      agentApi<Transmission[]>(
        `/${selected}/messages?limit=20`,
        "GET",
        undefined,
        signal,
      ),
    enabled: allowed && !!selected && !paused,
    refetchInterval: paused ? false : 5000,
  })
  const visibleMessages = messages.data?.filter(
    (message) =>
      showTelemetry ||
      !(
        message.type === "telemetry" ||
        (message.type === "event" &&
          ["moonraker.status", "moonraker.info"].includes(message.topic ?? ""))
      ),
  )
  const enrollment = useMutation({
    mutationFn: (id: string) =>
      agentApi<Enrollment>(`/${id}/enrollment`, "POST"),
    gcTime: 0,
    onSuccess: (data) => {
      setRegistration(data)
      setRotateTarget(null)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const create = useMutation({
    mutationFn: () =>
      agentApi<Agent>("/", "POST", {
        name: name.trim(),
        agent_type: agentType.trim(),
      }),
    onSuccess: (agent) => {
      setCreateOpen(false)
      setName("")
      setAgentType("generic")
      setSelected(agent.id)
      showSuccessToast("Agent created")
      enrollment.mutate(agent.id)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const toggle = useMutation({
    mutationFn: (agent: Agent) =>
      agentApi<Agent>(`/${agent.id}`, "PATCH", { enabled: !agent.enabled }),
    onSuccess: () => showSuccessToast("Agent updated"),
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const ping = useMutation({
    mutationFn: (id: string) =>
      agentApi<Transmission>(`/${id}/commands`, "POST", {
        id: crypto.randomUUID(),
        topic: "system.ping",
      }),
    onSuccess: () =>
      showSuccessToast("Ping queued; its reply will appear in recent messages"),
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const download = () => {
    if (!registration) return
    const base = (client.getConfig().baseURL || window.location.origin).replace(
      /\/$/,
      "",
    )
    const backendUrl = new URL(`${base}/api/v1/agents`, window.location.origin)
      .href
    const blob = new Blob(
      [JSON.stringify({ ...registration, backend_url: backendUrl }, null, 2)],
      { type: "application/json" },
    )
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement("a")
    anchor.href = url
    anchor.download = `agent-${registration.agent_id}-enrollment.json`
    anchor.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const columns: DataTableColumn<Agent>[] = [
    {
      accessorKey: "name",
      header: "Agent",
      cell: ({ row }) => (
        <div>
          <p className="font-medium">{row.original.name}</p>
          <p className="font-mono text-xs text-muted-foreground">
            {row.original.id}
          </p>
        </div>
      ),
    },
    { accessorKey: "agent_type", header: "Type" },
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
      header: "Actions",
      cell: ({ row }) => (
        <Button
          variant="outline"
          size="sm"
          onClick={() => setSelected(row.original.id)}
        >
          Details
        </Button>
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
      <QueryState
        pending={listing.isPending}
        error={listing.isError}
        loadingMessage="Loading agents…"
        errorMessage="Unable to load agents."
        onRetry={() => void listing.refetch()}
      />
      {listing.data && (
        <DataTable
          columns={columns}
          data={listing.data}
          manualPagination
          emptyMessage="No agents yet. Create an agent to connect your first device network."
        />
      )}
      <div className="flex items-center justify-end gap-3">
        <Button
          variant="outline"
          disabled={page === 0}
          onClick={() => setPage(page - 1)}
        >
          Previous
        </Button>
        <span>Page {page + 1}</span>
        <Button
          variant="outline"
          disabled={
            listing.isFetching || !listing.data || listing.data.length < 20
          }
          onClick={() => setPage(page + 1)}
        >
          Next
        </Button>
      </div>

      <Dialog
        open={createOpen}
        onOpenChange={(open) => {
          if (!create.isPending) setCreateOpen(open)
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New agent</DialogTitle>
            <DialogDescription>
              Create an identity, then download its one-time registration file.
            </DialogDescription>
          </DialogHeader>
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault()
              if (name.trim()) create.mutate()
            }}
          >
            <div className="space-y-2">
              <Label htmlFor={`${formId}-name`}>Name</Label>
              <Input
                id={`${formId}-name`}
                value={name}
                onChange={(event) => setName(event.target.value)}
                required
                maxLength={128}
                placeholder="Workshop"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor={`${formId}-type`}>Agent type</Label>
              <Input
                id={`${formId}-type`}
                value={agentType}
                onChange={(event) => setAgentType(event.target.value)}
                required
                pattern={"[a-z][a-z0-9_\\-]*"}
                maxLength={64}
                list={`${formId}-types`}
              />
              <datalist id={`${formId}-types`}>
                <option value="generic" />
                <option value="printer-bridge" />
                <option value="sensor-bridge" />
              </datalist>
              <p className="text-xs text-muted-foreground">
                A profile label. Available features depend on the adapters
                installed on the agent.
              </p>
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={create.isPending}
                onClick={() => setCreateOpen(false)}
              >
                Cancel
              </Button>
              <LoadingButton
                type="submit"
                loading={create.isPending}
                disabled={!name.trim()}
              >
                Create agent
              </LoadingButton>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {selected && (
        <DetailPanel
          open={!!selected}
          onOpenChange={(open) => {
            if (!open) {
              setSelected(null)
              setPaused(false)
            }
          }}
          title={detail.data?.name || "Agent details"}
          description="Manage configuration, connection and recent messages."
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            {paused ? (
              <Badge variant="outline" role="status">
                Live updates paused
              </Badge>
            ) : (
              <LiveFeedback
                updatedAt={detail.dataUpdatedAt}
                fetching={detail.isFetching}
                error={detail.isError}
                interval={5}
              />
            )}
            <Button
              variant="outline"
              size="sm"
              aria-pressed={paused}
              onClick={() => {
                setPaused(!paused)
                if (!paused)
                  void cache.cancelQueries({ queryKey: ["agents", user?.id] })
              }}
            >
              {paused ? <Play /> : <Pause />}
              {paused ? "Resume live updates" : "Pause live updates"}
            </Button>
          </div>
          <QueryState
            pending={detail.isPending}
            error={detail.isError}
            loadingMessage="Loading agent…"
            errorMessage="Unable to load agent details."
            onRetry={() => void detail.refetch()}
          />
          {detail.data && (
            <>
              <p className="break-all font-mono text-xs text-muted-foreground">
                {detail.data.id}
              </p>
              <div className="flex flex-wrap gap-2">
                <Badge variant="outline">{detail.data.agent_type}</Badge>
                <Badge variant="outline">
                  {(detail.data.configuration.instances?.length ?? 0) +
                    (detail.data.configuration.devices?.length ?? 0)}{" "}
                  instances
                </Badge>
                {Object.keys(detail.data.capabilities).map((name) => (
                  <Badge key={name} variant="secondary">
                    {name}
                  </Badge>
                ))}
              </div>
              {detail.data.config_error && (
                <p role="alert" className="text-sm text-destructive">
                  {detail.data.config_error}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                <LoadingButton
                  variant="outline"
                  loading={enrollment.isPending}
                  disabled={!detail.data.enabled}
                  onClick={() => setRotateTarget(detail.data!)}
                >
                  Register / rotate credentials
                </LoadingButton>
                <LoadingButton
                  variant="outline"
                  loading={toggle.isPending}
                  onClick={() => toggle.mutate(detail.data!)}
                >
                  {detail.data.enabled ? "Disable" : "Enable"}
                </LoadingButton>
                <LoadingButton
                  variant="outline"
                  loading={ping.isPending}
                  disabled={
                    !detail.data.online ||
                    detail.data.applied_revision !== detail.data.config_revision
                  }
                  onClick={() => ping.mutate(detail.data!.id)}
                >
                  Ping agent
                </LoadingButton>
              </div>
              <AgentIdentityEditor
                key={`name-${detail.data.id}`}
                agent={detail.data}
                refresh={refresh}
              />
              <ConfigEditor
                key={detail.data.id}
                agent={detail.data}
                refresh={refresh}
              />
              <PrinterAssignments
                key={`printers-${detail.data.id}`}
                agent={detail.data}
                refresh={refresh}
              />
              <h3 className="font-medium">Recent messages</h3>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={showTelemetry}
                  onChange={(event) => setShowTelemetry(event.target.checked)}
                />
                Show latest telemetry and printer snapshots
              </label>
              <QueryState
                pending={messages.isPending}
                error={messages.isError}
                loadingMessage="Loading messages…"
                errorMessage="Unable to load messages."
                onRetry={() => void messages.refetch()}
              />
              {visibleMessages?.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  No messages matching the current filter.
                </p>
              )}
              <div className="space-y-2">
                {visibleMessages?.map((message) => (
                  <details key={message.id} className="rounded-md border p-3">
                    <summary className="cursor-pointer text-sm">
                      <span className="font-medium">{message.topic}</span> ·{" "}
                      {message.type} · {message.state} ·{" "}
                      {formatTimestamp(message.created_at)}
                    </summary>
                    <pre className="mt-3 max-h-64 overflow-auto whitespace-pre-wrap break-all text-xs">
                      {JSON.stringify(
                        {
                          payload: message.payload,
                          ...(message.result ? { result: message.result } : {}),
                        },
                        null,
                        2,
                      )}
                    </pre>
                  </details>
                ))}
              </div>
            </>
          )}
        </DetailPanel>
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
      <Dialog
        open={!!registration}
        onOpenChange={(open) => {
          if (!open) {
            setRegistration(null)
            enrollment.reset()
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Agent registration ready</DialogTitle>
            <DialogDescription>
              Download the file for your agent. It can be used once and expires{" "}
              {formatTimestamp(registration?.expires_at)}.
            </DialogDescription>
          </DialogHeader>
          <p className="text-sm">
            Keep this file private. After registration, the agent stores its own
            credentials.
          </p>
          <p className="break-all font-mono text-xs">
            {registration?.agent_id}
          </p>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setRegistration(null)
                enrollment.reset()
              }}
            >
              Close
            </Button>
            <Button onClick={download}>
              <Download />
              Download registration
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

function ConfigEditor({
  agent,
  refresh,
}: {
  agent: Agent
  refresh: () => Promise<void>
}) {
  const id = useId()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [draft, setDraft] = useState(() =>
    JSON.stringify(agent.configuration, null, 2),
  )
  const [revision, setRevision] = useState(agent.config_revision)
  const [error, setError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (configuration: Record<string, unknown>) =>
      agentApi<Agent>(`/${agent.id}/config`, "PUT", {
        revision,
        configuration,
      }),
    onSuccess: (updated) => {
      setDraft(JSON.stringify(updated.configuration, null, 2))
      setRevision(updated.config_revision)
      setError(null)
      showSuccessToast("Configuration saved")
    },
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault()
        try {
          const configuration = JSON.parse(draft)
          if (
            !configuration ||
            typeof configuration !== "object" ||
            Array.isArray(configuration)
          )
            throw new Error("Configuration must be a JSON object")
          if (
            new TextEncoder().encode(JSON.stringify(configuration)).length >
            65536
          )
            throw new Error("Configuration must not exceed 64 KiB")
          setError(null)
          save.mutate(configuration)
        } catch (cause) {
          setError(cause instanceof Error ? cause.message : "Invalid JSON")
        }
      }}
    >
      <Label htmlFor={id}>Configuration (JSON)</Label>
      <p className="text-sm text-muted-foreground">
        Applied revision {agent.applied_revision} / desired{" "}
        {agent.config_revision}
      </p>
      {revision !== agent.config_revision && (
        <p role="alert" className="text-sm text-destructive">
          Configuration changed on the server. Reload before saving; your draft
          has been preserved.
        </p>
      )}
      <Textarea
        id={id}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        disabled={save.isPending}
        spellCheck={false}
        rows={16}
        className="font-mono text-xs"
      />
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <LoadingButton
          type="submit"
          loading={save.isPending}
          disabled={revision !== agent.config_revision}
        >
          Save configuration
        </LoadingButton>
        <Button
          type="button"
          variant="outline"
          disabled={save.isPending}
          onClick={() => {
            setDraft(JSON.stringify(agent.configuration, null, 2))
            setRevision(agent.config_revision)
            setError(null)
          }}
        >
          Reload configuration
        </Button>
      </div>
    </form>
  )
}

function AgentIdentityEditor({
  agent,
  refresh,
}: {
  agent: Agent
  refresh: () => Promise<void>
}) {
  const id = useId()
  const [name, setName] = useState(agent.name)
  const [agentType, setAgentType] = useState(agent.agent_type)
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const save = useMutation({
    mutationFn: () =>
      agentApi<Agent>(`/${agent.id}`, "PATCH", {
        name: name.trim(),
        agent_type: agentType.trim(),
      }),
    onSuccess: (updated) => {
      setName(updated.name)
      setAgentType(updated.agent_type)
      showSuccessToast("Agent details saved")
    },
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault()
        if (name.trim() && agentType.trim()) save.mutate()
      }}
    >
      <Label htmlFor={id}>Name</Label>
      <Input
        id={id}
        value={name}
        onChange={(event) => setName(event.target.value)}
        required
        maxLength={128}
        disabled={save.isPending}
      />
      <Label htmlFor={`${id}-type`}>Agent type</Label>
      <Input
        id={`${id}-type`}
        value={agentType}
        onChange={(event) => setAgentType(event.target.value)}
        required
        pattern={"[a-z][a-z0-9_\\-]*"}
        maxLength={64}
        disabled={save.isPending}
      />
      <LoadingButton
        type="submit"
        loading={save.isPending}
        disabled={
          !name.trim() ||
          !agentType.trim() ||
          (name.trim() === agent.name && agentType.trim() === agent.agent_type)
        }
      >
        Save details
      </LoadingButton>
    </form>
  )
}
