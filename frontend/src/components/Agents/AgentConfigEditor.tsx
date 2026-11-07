import { useMutation } from "@tanstack/react-query"
import { useId, useState } from "react"
import {
  type AgentConfiguration_Input,
  type AgentPublic,
  AgentsService,
} from "@/client"
import { JsonEditor, parseJson } from "@/components/Common/JsonEditor"
import { WarningNotice } from "@/components/Common/Notice"
import { Button } from "@/components/ui/button"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

/** Backend limit for a stored configuration. */
const MAX_CONFIG_BYTES = 65536
const pretty = (value: unknown) => JSON.stringify(value, null, 2)

/**
 * Raw JSON editor for the desired configuration, with optimistic revision
 * checking: edits made against an outdated revision cannot be saved.
 */
export function AgentConfigEditor({
  agent,
  refresh,
}: {
  agent: AgentPublic
  refresh: () => Promise<unknown>
}) {
  const id = useId()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [draft, setDraft] = useState(() => pretty(agent.configuration))
  const [revision, setRevision] = useState(agent.config_revision)
  const [error, setError] = useState("")
  const stale = revision !== agent.config_revision
  const save = useMutation({
    // The draft is free-form JSON; the backend validates its structure.
    mutationFn: async (configuration: AgentConfiguration_Input) =>
      (
        await AgentsService.config({
          path: { agent_id: agent.id },
          body: { revision, configuration },
        })
      ).data,
    onSuccess: (updated) => {
      setDraft(pretty(updated.configuration))
      setRevision(updated.config_revision)
      setError("")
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
          const configuration = parseJson(draft, true)
          if (
            new TextEncoder().encode(JSON.stringify(configuration)).length >
            MAX_CONFIG_BYTES
          )
            throw new Error("Configuration must not exceed 64 KiB")
          setError("")
          save.mutate(configuration)
        } catch (cause) {
          setError(cause instanceof Error ? cause.message : "Invalid JSON")
        }
      }}
    >
      <p className="text-sm text-muted-foreground">
        Applied revision {agent.applied_revision} / desired{" "}
        {agent.config_revision}
      </p>
      {stale && (
        <WarningNotice>
          Configuration changed on the server. Reload before saving; your draft
          has been preserved.
        </WarningNotice>
      )}
      <JsonEditor
        id={id}
        label="Configuration (JSON)"
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value)
          setError("")
        }}
        disabled={save.isPending}
        rows={16}
        className="text-xs"
        validate="object"
        error={error || undefined}
      />
      <div className="flex gap-2">
        <LoadingButton type="submit" loading={save.isPending} disabled={stale}>
          Save configuration
        </LoadingButton>
        <Button
          type="button"
          variant="outline"
          disabled={save.isPending}
          onClick={() => {
            setDraft(pretty(agent.configuration))
            setRevision(agent.config_revision)
            setError("")
          }}
        >
          Reload configuration
        </Button>
      </div>
    </form>
  )
}
