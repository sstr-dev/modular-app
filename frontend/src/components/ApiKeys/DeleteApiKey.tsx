import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Trash2 } from "lucide-react"
import { useState } from "react"

import { type ApiKeyPublic, ApiKeysService } from "@/client"
import { client } from "@/client/client.gen"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

export default function DeleteApiKey({
  apiKey,
  onSuccess,
  own = false,
}: {
  apiKey: ApiKeyPublic
  onSuccess: () => void
  own?: boolean
}) {
  const [open, setOpen] = useState(false)
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const mutation = useMutation({
    mutationFn: () =>
      own
        ? client.delete({
            url: "/api/v1/users/me/api-keys/{id}",
            path: { id: apiKey.id },
            security: [{ scheme: "bearer", type: "http" }],
            throwOnError: true,
          })
        : ApiKeysService.deleteApiKey({ path: { id: apiKey.id } }),
    onSuccess: () => {
      showSuccessToast("API key revoked")
      setOpen(false)
      onSuccess()
      for (const queryKey of [
        ["api_keys"],
        ["own_api_keys"],
        ["users"],
        ["logs"],
      ]) {
        void queryClient.invalidateQueries({ queryKey })
      }
    },
    onError: handleError.bind(showErrorToast),
  })

  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        if (!mutation.isPending) setOpen(value)
      }}
    >
      <DropdownMenuItem
        variant="destructive"
        onSelect={(event) => event.preventDefault()}
        onClick={() => setOpen(true)}
      >
        <Trash2 />
        Revoke API Key
      </DropdownMenuItem>
      <DialogContent
        className="sm:max-w-md"
        showCloseButton={!mutation.isPending}
      >
        <DialogHeader>
          <DialogTitle>Revoke API Key</DialogTitle>
          <DialogDescription>
            Revoke “{apiKey.name || apiKey.prefix}”? Integrations using this key
            will lose access immediately. This cannot be undone.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button
            variant="outline"
            disabled={mutation.isPending}
            onClick={() => setOpen(false)}
          >
            Cancel
          </Button>
          <LoadingButton
            variant="destructive"
            loading={mutation.isPending}
            onClick={() => mutation.mutate()}
          >
            Revoke
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
