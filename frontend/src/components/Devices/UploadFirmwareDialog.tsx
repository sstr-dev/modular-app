import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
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
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { firmwareKeys } from "./queryKeys"

type Form = { version: string; notes: string }

/** Upload of an ESP32 app image (`firmware.bin`) for over-the-air updates. */
export function UploadFirmwareDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [file, setFile] = useState<File | null>(null)
  const form = useForm<Form>({ defaultValues: { version: "", notes: "" } })
  const upload = useMutation({
    mutationFn: async ({ version, notes }: Form) => {
      if (!file) throw new Error("Choose a firmware file.")
      return (
        await DevicesService.uploadFirmware({
          body: {
            file,
            ...(version.trim() ? { version: version.trim() } : {}),
            ...(notes.trim() ? { notes: notes.trim() } : {}),
          },
        })
      ).data
    },
    onSuccess: (item) => {
      showSuccessToast(`${item.version} (${item.chip}) uploaded`)
      onClose()
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => invalidate(queryClient, firmwareKeys),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !upload.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Upload firmware</DialogTitle>
          <DialogDescription>
            The app image from the build (
            <code>.pio/build/&lt;board&gt;/firmware.bin</code>), not the merged
            factory image. Chip, board and version are read from the file.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => upload.mutate(values))}
        >
          <fieldset disabled={upload.isPending} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="firmware-file">Firmware file</Label>
              <Input
                id="firmware-file"
                type="file"
                accept=".bin"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </div>
            <TextField
              form={form}
              name="version"
              label="Version"
              description="Only for images without the station's version marker; leave empty otherwise."
              maxLength={64}
            />
            <TextField
              form={form}
              name="notes"
              label="Notes"
              multiline
              rows={2}
              maxLength={500}
            />
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={upload.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={upload.isPending}
              disabled={!file}
            >
              Upload
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
