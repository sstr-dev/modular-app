import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useId } from "react"
import { useForm } from "react-hook-form"
import { type AgentPublic, AgentsService } from "@/client"
import { TextField } from "@/components/Common/FormFields"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { agentKeys } from "./queryKeys"
import {
  AGENT_TYPE_SUGGESTIONS,
  type AgentIdentity,
  agentIdentitySchema,
} from "./schema"

/** Create an agent identity; the caller then starts its registration. */
export function CreateAgentDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void
  onCreated: (agent: AgentPublic) => void
}) {
  const typesId = useId()
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const form = useForm<AgentIdentity>({
    resolver: zodResolver(agentIdentitySchema),
    defaultValues: { name: "", agent_type: "generic" },
    mode: "onTouched",
  })
  const create = useMutation({
    mutationFn: async (body: AgentIdentity) =>
      (await AgentsService.create({ body })).data,
    onSuccess: (agent) => {
      showSuccessToast("Agent created")
      onCreated(agent)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => invalidate(queryClient, agentKeys),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !create.isPending) onClose()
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
          noValidate
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => create.mutate(values))}
        >
          <fieldset disabled={create.isPending} className="space-y-4">
            <TextField
              form={form}
              name="name"
              label="Name"
              maxLength={128}
              placeholder="Workshop"
            />
            <TextField
              form={form}
              name="agent_type"
              label="Agent type"
              maxLength={64}
              list={typesId}
              description="A profile label. Available features depend on the adapters installed on the agent."
            />
            <datalist id={typesId}>
              {AGENT_TYPE_SUGGESTIONS.map((type) => (
                <option key={type} value={type} />
              ))}
            </datalist>
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={create.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={create.isPending}>
              Create agent
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
