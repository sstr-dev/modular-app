import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { FlaskConical, Search } from "lucide-react"
import { useEffect, useState } from "react"
import { useForm } from "react-hook-form"
import {
  type CameraInput,
  type CameraPublic,
  type CameraSuggestion,
  PrintersService,
} from "@/client"
import {
  printersReadCamerasOptions,
  printersReadCamerasQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { QueryState } from "@/components/Common/QueryState"
import type { Printer } from "@/components/Printers/Details/shared"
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
import { handleError } from "@/utils"

type Values = {
  name: string
  stream_url: string
  snapshot_url: string
  username: string
  password: string
  clear_password: boolean
  auth: "basic" | "digest"
  rotation: string
  flip_horizontal: boolean
  flip_vertical: boolean
  snapshot_on_finish: boolean
  timelapse: boolean
  timelapse_mode: "interval" | "layer"
  timelapse_interval_s: string
}

const toValues = (camera: CameraPublic | null | undefined): Values => ({
  name: camera?.name ?? "Camera",
  stream_url: camera?.stream_url ?? "",
  snapshot_url: camera?.snapshot_url ?? "",
  username: camera?.username ?? "",
  password: "",
  clear_password: false,
  auth: camera?.auth ?? "basic",
  rotation: String(camera?.rotation ?? 0),
  flip_horizontal: camera?.flip_horizontal ?? false,
  flip_vertical: camera?.flip_vertical ?? false,
  snapshot_on_finish: camera?.snapshot_on_finish ?? true,
  timelapse: camera?.timelapse ?? false,
  timelapse_mode: camera?.timelapse_mode ?? "interval",
  timelapse_interval_s: String(camera?.timelapse_interval_s ?? 30),
})

const toInput = (values: Values): CameraInput => ({
  name: values.name.trim() || "Camera",
  stream_url: values.stream_url.trim() || null,
  snapshot_url: values.snapshot_url.trim() || null,
  username: values.username.trim() || null,
  // Empty keeps the stored password; "" removes it.
  password: values.clear_password ? "" : values.password || null,
  auth: values.auth,
  rotation: Number(values.rotation) as CameraInput["rotation"],
  flip_horizontal: values.flip_horizontal,
  flip_vertical: values.flip_vertical,
  snapshot_on_finish: values.snapshot_on_finish,
  timelapse: values.timelapse,
  timelapse_mode: values.timelapse_mode,
  timelapse_interval_s: Number(values.timelapse_interval_s) || 30,
})

/** URLs, credentials and orientation of one camera (superusers); `cameraId`
 * null adds a camera. */
export function CameraSettingsDialog({
  printer,
  cameraId,
  onClose,
}: {
  printer: Printer
  cameraId: string | null
  onClose: () => void
}) {
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const path = { printer_id: printer.id }
  const list = useQuery({
    ...printersReadCamerasOptions({ path }),
    enabled: cameraId !== null,
  })
  const current = list.data?.find((camera) => camera.id === cameraId)
  const form = useForm<Values>({ defaultValues: toValues(null) })
  const [preview, setPreview] = useState<string>()
  const [suggestions, setSuggestions] = useState<CameraSuggestion[]>()
  useEffect(() => {
    if (current) form.reset(toValues(current))
  }, [current, form])
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview)
    },
    [preview],
  )

  const refresh = () =>
    invalidate(cache, [
      printersReadCamerasQueryKey({ path }),
      ["printer-dashboard"],
    ])
  const save = useMutation({
    mutationFn: async (values: Values) =>
      cameraId === null
        ? (await PrintersService.createCamera({ path, body: toInput(values) }))
            .data
        : (
            await PrintersService.updateCamera({
              path: { ...path, camera_id: cameraId },
              body: toInput(values),
            })
          ).data,
    onSuccess: () => {
      showSuccessToast("Camera saved")
      void refresh()
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const remove = useMutation({
    mutationFn: async () => {
      const ok = await confirm({
        title: `Remove ${current?.name ?? "the camera"} of ${printer.name}?`,
        confirmLabel: "Remove",
        destructive: true,
      })
      if (!ok) return false
      if (cameraId === null) return false
      await PrintersService.deleteCamera({
        path: { ...path, camera_id: cameraId },
      })
      return true
    },
    onSuccess: (removed) => {
      if (!removed) return
      showSuccessToast("Camera removed")
      void refresh()
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const test = useMutation({
    mutationFn: async (values: Values) =>
      (
        await PrintersService.testCamera({
          path,
          query: cameraId ? { camera_id: cameraId } : undefined,
          body: toInput(values),
          responseType: "blob",
        })
      ).data as unknown as Blob,
    onSuccess: (image) => setPreview(URL.createObjectURL(image)),
    onError: async (error) => {
      setPreview(undefined)
      // The error body is a Blob as well (responseType "blob").
      const data = isAxiosError(error) ? error.response?.data : undefined
      if (data instanceof Blob) {
        try {
          const detail = JSON.parse(await data.text())?.detail
          if (typeof detail === "string") return showErrorToast(detail)
        } catch {
          // fall through
        }
      }
      handleError.call(showErrorToast, error)
    },
  })
  const detect = useMutation({
    mutationFn: async () =>
      (await PrintersService.moonrakerWebcams({ path })).data,
    onSuccess: (cams) => setSuggestions(cams),
    onError: handleError.bind(showErrorToast),
  })
  const apply = (cam: CameraSuggestion) => {
    form.setValue("name", cam.name, { shouldDirty: true })
    form.setValue("stream_url", cam.stream_url ?? "", { shouldDirty: true })
    form.setValue("snapshot_url", cam.snapshot_url ?? "", { shouldDirty: true })
    form.setValue("rotation", String(cam.rotation), { shouldDirty: true })
    form.setValue("flip_horizontal", cam.flip_horizontal, { shouldDirty: true })
    form.setValue("flip_vertical", cam.flip_vertical, { shouldDirty: true })
  }
  const busy = save.isPending || remove.isPending
  const hasPassword = current?.has_password === true
  const timelapse = form.watch("timelapse")
  const layerMode = form.watch("timelapse_mode") === "layer"

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose()
      }}
    >
      <DialogContent
        className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl"
        showCloseButton={!busy}
      >
        <DialogHeader>
          <DialogTitle>
            {cameraId === null
              ? `Add camera to ${printer.name}`
              : `${current?.name ?? "Camera"} of ${printer.name}`}
          </DialogTitle>
          <DialogDescription>
            The backend reads the camera (one connection for all viewers), so it
            must reach these URLs. A snapshot URL alone is polled once per
            second for the live view.
          </DialogDescription>
        </DialogHeader>
        <QueryState
          pending={cameraId !== null && list.isPending}
          error={list.isError}
          loadingMessage="Loading camera…"
          errorMessage="Unable to load the camera."
          onRetry={() => void list.refetch()}
        />
        <form
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => save.mutate(values))}
        >
          {printer.provider === "moonraker" && (
            <div className="space-y-2">
              <LoadingButton
                type="button"
                variant="outline"
                size="sm"
                loading={detect.isPending}
                onClick={() => detect.mutate()}
              >
                <Search /> Detect Moonraker webcams
              </LoadingButton>
              {suggestions?.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  Moonraker reports no webcams.
                </p>
              )}
              {suggestions?.map((cam) => (
                <div
                  key={cam.name}
                  className="flex items-center justify-between gap-2 rounded-md border p-2 text-sm"
                >
                  <div className="min-w-0">
                    <div className="font-medium">{cam.name}</div>
                    <div className="truncate text-muted-foreground">
                      {cam.stream_url ?? cam.snapshot_url}
                    </div>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={() => apply(cam)}
                  >
                    Use
                  </Button>
                </div>
              ))}
            </div>
          )}
          <TextField
            form={form}
            name="name"
            label="Name"
            placeholder="Nozzle, chamber, …"
            maxLength={64}
          />
          <TextField
            form={form}
            name="stream_url"
            label="Stream URL (MJPEG)"
            placeholder="http://printer.local/webcam/?action=stream"
            type="url"
          />
          <TextField
            form={form}
            name="snapshot_url"
            label="Snapshot URL"
            placeholder="http://printer.local/webcam/?action=snapshot"
            type="url"
            description="Used for still images; with no stream URL also for the live view."
          />
          <div className="grid gap-4 sm:grid-cols-3">
            <TextField
              form={form}
              name="username"
              label="User name"
              autoComplete="off"
            />
            <TextField
              form={form}
              name="password"
              label="Password"
              type="password"
              autoComplete="new-password"
              placeholder={hasPassword ? "Unchanged" : undefined}
            />
            <div className="space-y-2">
              <Label htmlFor="camera-auth">Authentication</Label>
              <NativeSelect id="camera-auth" {...form.register("auth")}>
                <option value="basic">Basic</option>
                <option value="digest">Digest</option>
              </NativeSelect>
            </div>
          </div>
          {hasPassword && (
            <CheckboxField
              form={form}
              name="clear_password"
              label="Remove the stored password"
            />
          )}
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-2">
              <Label htmlFor="camera-rotation">Rotation</Label>
              <NativeSelect id="camera-rotation" {...form.register("rotation")}>
                {[0, 90, 180, 270].map((degrees) => (
                  <option key={degrees} value={String(degrees)}>
                    {degrees}°
                  </option>
                ))}
              </NativeSelect>
            </div>
            <CheckboxField
              form={form}
              name="flip_horizontal"
              label="Mirror horizontally"
            />
            <CheckboxField
              form={form}
              name="flip_vertical"
              label="Mirror vertically"
            />
          </div>
          <fieldset className="space-y-3 rounded-md border p-3">
            <legend className="px-1 text-sm font-medium">With prints</legend>
            <CheckboxField
              form={form}
              name="snapshot_on_finish"
              label="Snapshot when a print ends"
              description="Stored with the print in the history."
            />
            <CheckboxField
              form={form}
              name="timelapse"
              label="Timelapse while printing"
              description="An MP4 when ffmpeg is installed on the server, else played as an image sequence."
            />
            {timelapse && (
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="camera-timelapse-mode">Capture</Label>
                  <NativeSelect
                    id="camera-timelapse-mode"
                    {...form.register("timelapse_mode")}
                  >
                    <option value="interval">Every interval</option>
                    <option value="layer">On layer change</option>
                  </NativeSelect>
                  {layerMode && (
                    <p className="text-sm text-muted-foreground">
                      Needs a printer that reports layers (e.g. Klipper with
                      SET_PRINT_STATS_INFO from the slicer); the nozzle is in
                      the image, it is not parked. The interval applies while no
                      layer is reported.
                    </p>
                  )}
                </div>
                <TextField
                  form={form}
                  name="timelapse_interval_s"
                  label={
                    layerMode
                      ? "Fallback interval (seconds)"
                      : "Interval (seconds)"
                  }
                  type="number"
                  min={5}
                  max={3600}
                />
              </div>
            )}
          </fieldset>
          <div className="space-y-2">
            <LoadingButton
              type="button"
              variant="outline"
              size="sm"
              loading={test.isPending}
              onClick={form.handleSubmit((values) => test.mutate(values))}
            >
              <FlaskConical /> Test
            </LoadingButton>
            {preview && (
              <img
                src={preview}
                alt="Camera test"
                className="max-h-64 rounded-md border"
              />
            )}
          </div>
          <DialogFooter className="gap-2">
            {current && (
              <Button
                type="button"
                variant="destructive"
                className="sm:mr-auto"
                disabled={busy}
                onClick={() => remove.mutate()}
              >
                Remove camera
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={save.isPending}>
              Save
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
