import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useForm } from "react-hook-form"
import { DevicesService } from "@/client"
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
import { PinField } from "./PinDialog"
import { deviceKeys } from "./queryKeys"
import { type Pairing, pairingSchema } from "./schema"

/** Enter the code a device shows on its display; creates the device. */
export function PairDeviceDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const form = useForm<Pairing>({
    resolver: zodResolver(pairingSchema),
    defaultValues: { code: "", name: "", pin: "" },
    mode: "onTouched",
  })
  const claim = useMutation({
    mutationFn: async (body: Pairing) =>
      (await DevicesService.claimPairing({ body })).data,
    onSuccess: (device) => {
      showSuccessToast(
        `${device.name} paired. It fetches its token within a few seconds.`,
      )
      onClose()
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => invalidate(queryClient, deviceKeys),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !claim.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Pair device</DialogTitle>
          <DialogDescription>
            A device without token shows a 6-digit code on its display. Codes
            are valid for a few minutes.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => claim.mutate(values))}
        >
          <fieldset disabled={claim.isPending} className="space-y-4">
            <TextField
              form={form}
              name="code"
              label="Pairing code"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              placeholder="123456"
              controlClassName="font-mono tracking-widest"
            />
            <TextField
              form={form}
              name="name"
              label="Name"
              maxLength={128}
              placeholder="Spool station"
            />
            <PinField form={form} />
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={claim.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={claim.isPending}>
              Pair device
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
