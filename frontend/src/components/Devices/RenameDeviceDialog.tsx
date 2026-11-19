import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useForm } from "react-hook-form"
import { type DevicePublic, DevicesService } from "@/client"
import { TextField } from "@/components/Common/FormFields"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { deviceKeys } from "./queryKeys"
import { type Rename, renameSchema } from "./schema"

export function RenameDeviceDialog({
  device,
  onClose,
}: {
  device: DevicePublic
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const { showErrorToast } = useCustomToast()
  const form = useForm<Rename>({
    resolver: zodResolver(renameSchema),
    defaultValues: { name: device.name },
    mode: "onTouched",
  })
  const rename = useMutation({
    mutationFn: async (body: Rename) =>
      (
        await DevicesService.updateDevice({
          path: { device_id: device.id },
          body,
        })
      ).data,
    onSuccess: onClose,
    onError: handleError.bind(showErrorToast),
    onSettled: () => invalidate(queryClient, deviceKeys),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !rename.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Rename device</DialogTitle>
        </DialogHeader>
        <form
          noValidate
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => rename.mutate(values))}
        >
          <fieldset disabled={rename.isPending}>
            <TextField form={form} name="name" label="Name" maxLength={128} />
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={rename.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={rename.isPending}>
              Save
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
