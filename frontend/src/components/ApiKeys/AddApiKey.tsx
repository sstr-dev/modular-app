import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Copy, Plus } from "lucide-react"
import { useState } from "react"

import { ApiKeysService } from "@/client"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { ApiKeyForm, type ApiKeyFormData } from "./ApiKeyForm"
import { apiKeyKeys } from "./queryKeys"

export default function AddApiKey({ own = false }: { own?: boolean }) {
  const [open, setOpen] = useState(false)
  const [createdKey, setCreatedKey] = useState<string | null>(null)
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const mutation = useMutation({
    mutationFn: (body: ApiKeyFormData) =>
      own
        ? ApiKeysService.createOwnApiKey({ body })
        : ApiKeysService.createApiKey({ body }),
    gcTime: 0,
    onSuccess: ({ data }) => {
      setCreatedKey(data.key)
      void invalidate(queryClient, apiKeyKeys)
    },
    onError: handleError.bind(showErrorToast),
  })

  const close = () => {
    if (mutation.isPending) return
    setOpen(false)
    setCreatedKey(null)
    mutation.reset()
  }

  const copy = async () => {
    if (!createdKey) return
    try {
      await navigator.clipboard.writeText(createdKey)
      showSuccessToast("API key copied")
    } catch {
      showErrorToast("Could not copy the key. Select and copy it manually.")
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(value) => (value ? setOpen(true) : close())}
    >
      <DialogTrigger asChild>
        <Button>
          <Plus />
          Add API Key
        </Button>
      </DialogTrigger>
      <DialogContent
        className="sm:max-w-lg"
        showCloseButton={!mutation.isPending && !createdKey}
        onInteractOutside={(event) => {
          if (mutation.isPending || createdKey) event.preventDefault()
        }}
        onEscapeKeyDown={(event) => {
          if (mutation.isPending || createdKey) event.preventDefault()
        }}
      >
        <DialogHeader>
          <DialogTitle>
            {createdKey ? "API Key Created" : "Add API Key"}
          </DialogTitle>
          <DialogDescription>
            {createdKey
              ? "This key is shown only once. Copy it before closing."
              : own
                ? "Create a personal key with your account's access. Read-only keys restrict access to reading."
                : "Create a key for an integration with its own service account."}
          </DialogDescription>
        </DialogHeader>
        {createdKey ? (
          <>
            <code
              className="rounded-md bg-muted p-4 text-sm break-all select-all"
              data-testid="created-api-key"
            >
              {createdKey}
            </code>
            <DialogFooter>
              <Button variant="outline" onClick={copy}>
                <Copy />
                Copy
              </Button>
              <Button onClick={close}>Done</Button>
            </DialogFooter>
          </>
        ) : (
          <ApiKeyForm
            isPending={mutation.isPending}
            onSubmit={(values) => mutation.mutate(values)}
            onCancel={close}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
