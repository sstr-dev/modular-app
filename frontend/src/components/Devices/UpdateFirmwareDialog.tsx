import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { type DevicePublic, DevicesService } from "@/client"
import { devicesListFirmwareOptions } from "@/client/@tanstack/react-query.gen"
import { WarningNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { formatBytes } from "@/lib/utils"
import { formatTimestamp, handleError } from "@/utils"
import { fitsDevice } from "./firmware"
import { deviceKeys } from "./queryKeys"

/** Picks a matching firmware file and tells the device to install it. */
export function UpdateFirmwareDialog({
  device,
  onClose,
}: {
  device: DevicePublic
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const listing = useQuery(devicesListFirmwareOptions())
  const matching = (listing.data ?? []).filter((item) =>
    fitsDevice(device, item),
  )
  const [chosen, setChosen] = useState("")
  const selected =
    matching.find((item) => item.id === chosen) ??
    matching.find((item) => item.version !== device.firmware) ??
    matching[0] ??
    null
  const installed = selected?.version === device.firmware
  const start = useMutation({
    mutationFn: async (firmwareId: string) =>
      (
        await DevicesService.updateDeviceFirmware({
          path: { device_id: device.id },
          body: { firmware_id: firmwareId },
        })
      ).data,
    onSuccess: (_data) => {
      showSuccessToast(
        `${device.name} is downloading ${selected?.version}; it restarts when done.`,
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
        if (!open && !start.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Update firmware</DialogTitle>
          <DialogDescription>
            {device.name} runs {device.firmware ?? "an unknown version"}
            {device.chip ? ` on ${device.chip}` : ""}. It downloads the image
            from this server, checks it and restarts; the current firmware stays
            if anything fails.
          </DialogDescription>
        </DialogHeader>
        <QueryState
          pending={listing.isPending}
          error={listing.isError}
          loadingMessage="Loading firmware files…"
          errorMessage="Unable to load firmware files."
          onRetry={() => void listing.refetch()}
        />
        {listing.data && matching.length === 0 && (
          <WarningNotice title="No matching firmware">
            Upload a firmware file for {device.chip ?? "this device's chip"}{" "}
            under "Firmware files".
          </WarningNotice>
        )}
        {selected && (
          <div className="space-y-2">
            <Label htmlFor="update-firmware">Firmware</Label>
            <NativeSelect
              id="update-firmware"
              value={selected.id}
              disabled={start.isPending}
              onChange={(event) => setChosen(event.target.value)}
            >
              {matching.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.version} · {formatTimestamp(item.created_at)}
                </option>
              ))}
            </NativeSelect>
            <p className="text-xs text-muted-foreground break-all">
              {selected.filename} · {formatBytes(selected.size)}
              {selected.notes ? ` · ${selected.notes}` : ""}
            </p>
            {installed && (
              <p className="text-xs text-warning">
                The device already runs this version.
              </p>
            )}
          </div>
        )}
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            disabled={start.isPending}
            onClick={onClose}
          >
            Cancel
          </Button>
          <LoadingButton
            loading={start.isPending}
            disabled={!selected || installed}
            onClick={() => {
              if (selected) start.mutate(selected.id)
            }}
          >
            Install
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
