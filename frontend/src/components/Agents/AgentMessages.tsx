import { useQuery } from "@tanstack/react-query"
import { useId, useState } from "react"
import type { TransmissionPublic } from "@/client"
import { agentsMessagesOptions } from "@/client/@tanstack/react-query.gen"
import { Disclosure } from "@/components/Common/Disclosure"
import { QueryState } from "@/components/Common/QueryState"
import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import { formatTimestamp } from "@/utils"

/** Frequent status snapshots, hidden unless asked for. */
const isTelemetry = (message: TransmissionPublic) =>
  message.type === "telemetry" ||
  (message.type === "event" &&
    ["moonraker.status", "moonraker.info"].includes(message.topic ?? ""))

/** The agent's latest telemetry, events and command results. */
export function AgentMessages({
  agentId,
  live,
}: {
  agentId: string
  /** Poll for new messages (off while live updates are paused). */
  live: boolean
}) {
  const id = useId()
  const [showTelemetry, setShowTelemetry] = useState(false)
  const messages = useQuery({
    ...agentsMessagesOptions({
      path: { agent_id: agentId },
      query: { limit: 20 },
    }),
    enabled: live,
    refetchInterval: live ? 5000 : false,
  })
  const visible = messages.data?.filter(
    (message) => showTelemetry || !isTelemetry(message),
  )
  return (
    <section className="space-y-3" aria-labelledby={`${id}-heading`}>
      <h3 id={`${id}-heading`} className="font-medium">
        Recent messages
      </h3>
      <div className="flex items-center gap-2">
        <Checkbox
          id={`${id}-telemetry`}
          checked={showTelemetry}
          onCheckedChange={(checked) => setShowTelemetry(checked === true)}
        />
        <Label htmlFor={`${id}-telemetry`} className="font-normal">
          Show latest telemetry and printer snapshots
        </Label>
      </div>
      <QueryState
        pending={messages.isPending && live}
        error={messages.isError}
        loadingMessage="Loading messages…"
        errorMessage="Unable to load messages."
        onRetry={() => void messages.refetch()}
      />
      {visible?.length === 0 && (
        <p className="text-sm text-muted-foreground">
          No messages matching the current filter.
        </p>
      )}
      <div className="space-y-2">
        {visible?.map((message) => (
          <Disclosure
            key={message.id}
            bordered
            summary={
              <>
                <span className="font-medium">{message.topic}</span> ·{" "}
                {message.type} · {message.state} ·{" "}
                {formatTimestamp(message.created_at)}
              </>
            }
          >
            <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all font-mono text-xs">
              {JSON.stringify(
                {
                  payload: message.payload,
                  ...(message.result ? { result: message.result } : {}),
                },
                null,
                2,
              )}
            </pre>
          </Disclosure>
        ))}
      </div>
    </section>
  )
}
