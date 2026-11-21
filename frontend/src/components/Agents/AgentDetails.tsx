import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pause, Play } from "lucide-react"
import { useState } from "react"
import { type AgentPublic, AgentsService } from "@/client"
import { agentsReadOptions } from "@/client/@tanstack/react-query.gen"
import { DetailPanel, LiveFeedback } from "@/components/Common/DetailPanel"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { AgentConfigEditor } from "./AgentConfigEditor"
import { AgentIdentityForm } from "./AgentIdentityForm"
import { AgentMessages } from "./AgentMessages"
import { PrinterAssignments } from "./PrinterAssignments"
import { agentKeys } from "./queryKeys"

/** Side panel for one agent: status, actions, configuration and messages. */
export function AgentDetails({
  agentId,
  registering,
  onClose,
  onRegister,
}: {
  agentId: string
  /** A registration for this agent is being created. */
  registering: boolean
  onClose: () => void
  onRegister: (agent: AgentPublic) => void
}) {
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [paused, setPaused] = useState(false)
  const refresh = async () => {
    await invalidate(queryClient, agentKeys)
  }
  const detail = useQuery({
    ...agentsReadOptions({ path: { agent_id: agentId } }),
    enabled: !paused,
    refetchInterval: paused ? false : 5000,
  })
  const toggle = useMutation({
    mutationFn: (agent: AgentPublic) =>
      AgentsService.patch({
        path: { agent_id: agent.id },
        body: { enabled: !agent.enabled },
      }),
    onSuccess: () => showSuccessToast("Agent updated"),
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const ping = useMutation({
    mutationFn: (id: string) =>
      AgentsService.command({
        path: { agent_id: id },
        body: { id: crypto.randomUUID(), topic: "system.ping" },
      }),
    onSuccess: () =>
      showSuccessToast("Ping queued; its reply will appear in recent messages"),
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const agent = detail.data
  return (
    <DetailPanel
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title={agent?.name || "Agent details"}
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
              for (const queryKey of agentKeys)
                void queryClient.cancelQueries({ queryKey })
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
      {agent && (
        <>
          <p className="break-all font-mono text-xs text-muted-foreground">
            {agent.id}
          </p>
          <div className="flex flex-wrap gap-2">
            <Badge variant="outline">{agent.agent_type}</Badge>
            <Badge variant="outline" title="Version reported by the agent">
              {agent.agent_version
                ? `Agent ${agent.agent_version}`
                : "Version unknown"}
            </Badge>
            <Badge variant="outline">
              {(agent.configuration.instances?.length ?? 0) +
                (agent.configuration.devices?.length ?? 0)}{" "}
              instances
            </Badge>
            {Object.keys(agent.capabilities).map((name) => (
              <Badge key={name} variant="secondary">
                {name}
              </Badge>
            ))}
          </div>
          {agent.config_error && (
            <ErrorNotice>{agent.config_error}</ErrorNotice>
          )}
          <div className="flex flex-wrap gap-2">
            <LoadingButton
              variant="outline"
              loading={registering}
              disabled={!agent.enabled}
              onClick={() => onRegister(agent)}
            >
              Register / rotate credentials
            </LoadingButton>
            <LoadingButton
              variant="outline"
              loading={toggle.isPending}
              onClick={() => toggle.mutate(agent)}
            >
              {agent.enabled ? "Disable" : "Enable"}
            </LoadingButton>
            <LoadingButton
              variant="outline"
              loading={ping.isPending}
              disabled={
                !agent.online ||
                agent.applied_revision !== agent.config_revision
              }
              onClick={() => ping.mutate(agent.id)}
            >
              Ping agent
            </LoadingButton>
          </div>
          <AgentIdentityForm agent={agent} refresh={refresh} />
          <AgentConfigEditor agent={agent} refresh={refresh} />
          <PrinterAssignments agent={agent} refresh={refresh} />
          <AgentMessages agentId={agent.id} live={!paused} />
        </>
      )}
    </DetailPanel>
  )
}
