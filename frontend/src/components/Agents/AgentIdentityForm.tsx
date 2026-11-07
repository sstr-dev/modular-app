import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation } from "@tanstack/react-query"
import { useForm } from "react-hook-form"
import { type AgentPublic, AgentsService } from "@/client"
import { TextField } from "@/components/Common/FormFields"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { type AgentIdentity, agentIdentitySchema } from "./schema"

/** Rename an agent or change its type label. */
export function AgentIdentityForm({
  agent,
  refresh,
}: {
  agent: AgentPublic
  refresh: () => Promise<unknown>
}) {
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const form = useForm<AgentIdentity>({
    resolver: zodResolver(agentIdentitySchema),
    defaultValues: { name: agent.name, agent_type: agent.agent_type },
    mode: "onTouched",
  })
  const save = useMutation({
    mutationFn: async (body: AgentIdentity) =>
      (await AgentsService.patch({ path: { agent_id: agent.id }, body })).data,
    onSuccess: (updated) => {
      // The saved values become the new baseline for "unchanged".
      form.reset({ name: updated.name, agent_type: updated.agent_type })
      showSuccessToast("Agent details saved")
    },
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  return (
    <form
      noValidate
      className="space-y-3"
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
    >
      <fieldset disabled={save.isPending} className="space-y-3">
        <TextField form={form} name="name" label="Name" maxLength={128} />
        <TextField
          form={form}
          name="agent_type"
          label="Agent type"
          maxLength={64}
        />
      </fieldset>
      <LoadingButton
        type="submit"
        loading={save.isPending}
        disabled={!form.formState.isDirty}
      >
        Save details
      </LoadingButton>
    </form>
  )
}
