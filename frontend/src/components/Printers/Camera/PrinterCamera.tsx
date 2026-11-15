import {
  CameraOff,
  Maximize,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Settings,
  Video,
} from "lucide-react"
import { useRef, useState } from "react"
import type { CameraView } from "@/client"
import { EmptyState } from "@/components/Common/EmptyState"
import { IconButton } from "@/components/Common/IconButton"
import { CameraSettingsDialog } from "@/components/Printers/Camera/CameraSettings"
import {
  type CameraMode,
  useCameraImage,
} from "@/components/Printers/Camera/useCameraImage"
import type { Printer } from "@/components/Printers/Details/shared"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Spinner } from "@/components/ui/spinner"
import useAuth from "@/hooks/useAuth"
import { cn } from "@/lib/utils"

/** CSS transform for the camera's mounting orientation. */
export function orientation(view: CameraView | null | undefined) {
  if (!view) return undefined
  const parts = []
  if (view.rotation) parts.push(`rotate(${view.rotation}deg)`)
  // A quarter turn keeps the image inside the 16:9 frame.
  if (view.rotation === 90 || view.rotation === 270) parts.push("scale(0.5625)")
  if (view.flip_horizontal) parts.push("scaleX(-1)")
  if (view.flip_vertical) parts.push("scaleY(-1)")
  return parts.length ? parts.join(" ") : undefined
}

/** Camera image in a 16:9 frame; states for loading and errors. */
export function CameraFrame({
  printer,
  camera,
  mode,
  refreshMs,
  className,
  compact = false,
}: {
  printer: Printer
  camera: CameraView
  mode: CameraMode
  refreshMs?: number
  className?: string
  compact?: boolean
}) {
  const { src, error, retry } = useCameraImage(
    printer.id,
    camera.id,
    mode,
    refreshMs,
  )
  return (
    <div
      className={cn(
        "relative aspect-video overflow-hidden rounded-md bg-muted",
        className,
      )}
    >
      {src && (
        <img
          src={src}
          alt={`${camera.name} of ${printer.name}`}
          className="absolute inset-0 size-full object-contain"
          style={{ transform: orientation(camera) }}
        />
      )}
      {!src && !error && (
        <div className="absolute inset-0 flex items-center justify-center">
          <Spinner aria-label="Loading camera image" />
        </div>
      )}
      {error && (
        <div
          className={cn(
            "absolute inset-0 flex flex-col items-center justify-center gap-2 p-3 text-center text-muted-foreground",
            src && "bg-background/80",
          )}
          role="status"
        >
          <CameraOff className="size-6" aria-hidden="true" />
          {!compact && <p className="text-sm">{error}</p>}
          {!compact && (
            <Button variant="outline" size="sm" onClick={retry}>
              <RefreshCw /> Retry
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

function CameraCard({
  printer,
  camera,
  onEdit,
}: {
  printer: Printer
  camera: CameraView
  onEdit?: () => void
}) {
  const [live, setLive] = useState(false)
  const frame = useRef<HTMLDivElement>(null)
  return (
    <section
      aria-label={camera.name}
      className={cardVariants({ className: "min-w-0 space-y-3 p-4" })}
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="truncate font-semibold">{camera.name}</h3>
        <div className="flex items-center gap-1">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setLive(!live)}
            aria-pressed={live}
          >
            {live ? <Pause /> : <Play />}
            {live ? "Pause" : "Live"}
          </Button>
          <IconButton
            label="Full screen"
            onClick={() => void frame.current?.requestFullscreen()}
          >
            <Maximize />
          </IconButton>
          {onEdit && (
            <IconButton label={`Settings of ${camera.name}`} onClick={onEdit}>
              <Settings />
            </IconButton>
          )}
        </div>
      </div>
      <div ref={frame} className="bg-black [&:fullscreen>div]:h-full">
        <CameraFrame
          key={live ? "live" : "snapshot"}
          printer={printer}
          camera={camera}
          mode={live ? "live" : "snapshot"}
          className="rounded-none"
        />
      </div>
    </section>
  )
}

/** Camera tab of the printer detail page: every camera, live on demand. */
export function CameraTab({ printer }: { printer: Printer }) {
  const { user } = useAuth()
  const admin = user?.is_superuser === true
  // undefined: closed, null: new camera, else the camera's id.
  const [editing, setEditing] = useState<string | null>()
  const cameras = printer.cameras ?? []
  return (
    <div className="space-y-4">
      {admin && (
        <div className="flex justify-end">
          <Button
            variant="outline"
            onClick={() => setEditing(null)}
            disabled={cameras.length >= 8}
          >
            <Plus /> Add camera
          </Button>
        </div>
      )}
      {cameras.length === 0 && (
        <EmptyState
          compact
          icon={Video}
          title="No camera"
          description="The backend reads the cameras and passes the image on, so the browser needs no access to the printer network."
        />
      )}
      <div className="grid gap-4 xl:grid-cols-2">
        {cameras.map((camera) => (
          <CameraCard
            key={camera.id}
            printer={printer}
            camera={camera}
            onEdit={admin ? () => setEditing(camera.id) : undefined}
          />
        ))}
      </div>
      {editing !== undefined && (
        <CameraSettingsDialog
          printer={printer}
          cameraId={editing}
          onClose={() => setEditing(undefined)}
        />
      )}
    </div>
  )
}
