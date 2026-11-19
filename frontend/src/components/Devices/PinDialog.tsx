import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { type UseFormReturn, useForm } from "react-hook-form"
import { type DevicePublic, DevicesService } from "@/client"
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
import { deviceKeys } from "./queryKeys"
import { type Pin, pinSchema } from "./schema"

/** PIN input shared by pairing and "Set PIN". */
export function PinField<T extends Pin>({ form }: { form: UseFormReturn<T> }) {
  const pinForm = form as unknown as UseFormReturn<Pin>
  return (
    <TextField
      form={pinForm}
      name="pin"
      label="PIN"
      description="4 to 8 digits. Unlocks the settings on the device's own web page (open its IP address in a browser)."
      type="password"
      inputMode="numeric"
      autoComplete="new-password"
      maxLength={8}
      controlClassName="font-mono tracking-widest"
    />
  )
}

/** Sends a new local page PIN to the device; it must be online. */
export function PinDialog({
  device,
  onClose,
}: {
  device: DevicePublic
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const form = useForm<Pin>({
    resolver: zodResolver(pinSchema),
    defaultValues: { pin: "" },
    mode: "onTouched",
  })
  const save = useMutation({
    mutationFn: async (body: Pin) =>
      (
        await DevicesService.setDevicePin({
          path: { device_id: device.id },
          body,
        })
      ).data,
    onSuccess: () => {
      showSuccessToast(`PIN set on ${device.name}.`)
      onClose()
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => invalidate(queryClient, deviceKeys),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !save.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Set PIN</DialogTitle>
          <DialogDescription>
            Replaces the PIN of {device.name}. The device must be online; it
            stores only a hash of the PIN.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => save.mutate(values))}
        >
          <fieldset disabled={save.isPending} className="space-y-4">
            <PinField form={form} />
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={save.isPending}>
              Set PIN
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
