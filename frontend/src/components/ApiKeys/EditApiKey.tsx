import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Pencil } from "lucide-react"
import { useState } from "react"

import { type ApiKeyPublic, ApiKeysService } from "@/client"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { ApiKeyForm, type ApiKeyFormData } from "./ApiKeyForm"

export default function EditApiKey({
  apiKey,
  onSuccess,
}: {
  apiKey: ApiKeyPublic
  onSuccess: () => void
}) {
  const [open, setOpen] = useState(false)
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const mutation = useMutation({
    mutationFn: (body: ApiKeyFormData) =>
      ApiKeysService.updateApiKey({ path: { id: apiKey.id }, body }),
    onSuccess: () => {
      showSuccessToast("API key updated")
      setOpen(false)
      onSuccess()
      void queryClient.invalidateQueries({ queryKey: ["api_keys"] })
      void queryClient.invalidateQueries({ queryKey: ["logs"] })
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
        onSelect={(event) => event.preventDefault()}
        onClick={() => setOpen(true)}
      >
        <Pencil />
        Edit API Key
      </DropdownMenuItem>
      <DialogContent
        className="sm:max-w-lg"
        showCloseButton={!mutation.isPending}
      >
        <DialogHeader>
          <DialogTitle>Edit API Key</DialogTitle>
          <DialogDescription>
            Update the name, role and allowed IP addresses.
          </DialogDescription>
        </DialogHeader>
        <ApiKeyForm
          defaultValues={{
            name: apiKey.name ?? "",
            role: apiKey.role ?? "read_write",
            allowed_ips: apiKey.allowed_ips ?? "0.0.0.0/0",
          }}
          isPending={mutation.isPending}
          onSubmit={(values) => mutation.mutate(values)}
          onCancel={() => setOpen(false)}
        />
      </DialogContent>
    </Dialog>
  )
}
