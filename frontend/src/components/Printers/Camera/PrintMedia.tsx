import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  Download,
  Film,
  Image as ImageIcon,
  Pause,
  Play,
  Trash2,
} from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { PrintersService, type PrintMediaPublic } from "@/client"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { IconButton } from "@/components/Common/IconButton"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

const MJPEG = "video/x-motion-jpeg"

const formatSize = (bytes: number) =>
  bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`
const FPS = 24

/** Snapshots and timelapses of the listed prints, by job id. */
export function usePrintMedia(jobIds: string[]) {
  const { can } = useAuth()
  const ids = [...jobIds].sort()
  const { data } = useQuery({
    queryKey: ["print-media", ids],
    queryFn: async ({ signal }) =>
      (await PrintersService.listMedia({ query: { job_id: ids }, signal }))
        .data,
    enabled: ids.length > 0 && can("printers:details"),
    // Media appear shortly after a print ends (timelapse rendering).
    refetchInterval: 60_000,
  })
  return useMemo(() => {
    const result = new Map<string, PrintMediaPublic[]>()
    for (const item of data ?? [])
      result.set(item.job_id, [...(result.get(item.job_id) ?? []), item])
    return result
  }, [data])
}

const label = (media: PrintMediaPublic) =>
  `${media.kind === "timelapse" ? "Timelapse" : "Snapshot"} · ${media.camera_name}`

/** Buttons of one print's media; each opens the image or video. */
export function PrintMediaButtons({ media }: { media?: PrintMediaPublic[] }) {
  const [open, setOpen] = useState<PrintMediaPublic>()
  if (!media?.length) return <span className="text-muted-foreground">—</span>
  return (
    <div className="flex flex-wrap gap-1">
      {media.map((item) => (
        <IconButton
          key={item.id}
          label={label(item)}
          onClick={() => setOpen(item)}
        >
          {item.kind === "timelapse" ? <Film /> : <ImageIcon />}
        </IconButton>
      ))}
      {open && <MediaDialog media={open} onClose={() => setOpen(undefined)} />}
    </div>
  )
}

/** JPEG frames of an MJPEG file (start/end markers). */
function splitJpegs(bytes: Uint8Array): Blob[] {
  const frames: Blob[] = []
  let start = -1
  for (let i = 0; i < bytes.length - 1; i++) {
    if (bytes[i] !== 0xff) continue
    if (bytes[i + 1] === 0xd8 && start < 0) start = i
    else if (bytes[i + 1] === 0xd9 && start >= 0) {
      frames.push(new Blob([bytes.slice(start, i + 2)], { type: "image/jpeg" }))
      start = -1
      i++
    }
  }
  return frames
}

/** Plays an MJPEG timelapse (stored without ffmpeg on the server). */
function MjpegPlayer({ blob, name }: { blob: Blob; name: string }) {
  const [urls, setUrls] = useState<string[]>([])
  const [frame, setFrame] = useState(0)
  const [playing, setPlaying] = useState(true)
  useEffect(() => {
    let created: string[] = []
    let cancelled = false
    void blob.arrayBuffer().then((buffer) => {
      if (cancelled) return
      created = splitJpegs(new Uint8Array(buffer)).map((item) =>
        URL.createObjectURL(item),
      )
      setUrls(created)
    })
    return () => {
      cancelled = true
      for (const url of created) URL.revokeObjectURL(url)
    }
  }, [blob])
  useEffect(() => {
    if (!playing || urls.length < 2) return
    const timer = setInterval(
      () => setFrame((value) => (value + 1) % urls.length),
      1000 / FPS,
    )
    return () => clearInterval(timer)
  }, [playing, urls.length])
  if (!urls.length) return null
  return (
    <div className="space-y-2">
      <img
        src={urls[frame]}
        alt={name}
        className="max-h-[70vh] w-full rounded-md bg-black object-contain"
      />
      <div className="flex items-center gap-3">
        <IconButton
          label={playing ? "Pause" : "Play"}
          onClick={() => setPlaying(!playing)}
        >
          {playing ? <Pause /> : <Play />}
        </IconButton>
        <input
          type="range"
          min={0}
          max={urls.length - 1}
          value={frame}
          aria-label="Frame"
          className="flex-1"
          onChange={(event) => {
            setPlaying(false)
            setFrame(Number(event.target.value))
          }}
        />
        <span className="text-sm tabular-nums text-muted-foreground">
          {frame + 1} / {urls.length}
        </span>
      </div>
    </div>
  )
}

function MediaDialog({
  media,
  onClose,
}: {
  media: PrintMediaPublic
  onClose: () => void
}) {
  const { user } = useAuth()
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const content = useQuery({
    queryKey: ["print-media", "content", media.id],
    queryFn: async ({ signal }) =>
      (
        await PrintersService.downloadMedia({
          path: { media_id: media.id },
          responseType: "blob",
          signal,
        })
      ).data as unknown as Blob,
    staleTime: Number.POSITIVE_INFINITY,
  })
  // Created and revoked by the same effect: a cached file (second opening)
  // gets a fresh URL even when React re-runs the effect (StrictMode).
  const [url, setUrl] = useState<string>()
  useEffect(() => {
    if (!content.data) return
    const created = URL.createObjectURL(content.data)
    setUrl(created)
    return () => {
      URL.revokeObjectURL(created)
      setUrl(undefined)
    }
  }, [content.data])
  const remove = useMutation({
    mutationFn: async () => {
      const ok = await confirm({
        title: `Delete this ${media.kind}?`,
        confirmLabel: "Delete",
        destructive: true,
      })
      if (!ok) return false
      await PrintersService.deleteMedia({ path: { media_id: media.id } })
      return true
    },
    onSuccess: (deleted) => {
      if (!deleted) return
      showSuccessToast("Deleted")
      void cache.invalidateQueries({ queryKey: ["print-media"] })
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const extension =
    media.media_type === "video/mp4"
      ? "mp4"
      : media.media_type === MJPEG
        ? "mjpeg"
        : "jpg"
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>{label(media)}</DialogTitle>
          <DialogDescription>
            {new Date(media.created_at).toLocaleString()}
            {media.frames != null && ` · ${media.frames} frames`}
            {` · ${formatSize(media.size)}`}
          </DialogDescription>
        </DialogHeader>
        <QueryState
          pending={content.isPending}
          error={content.isError}
          loadingMessage="Loading…"
          errorMessage="Unable to load the file."
          onRetry={() => void content.refetch()}
        />
        {url && media.kind === "snapshot" && (
          <img
            src={url}
            alt={label(media)}
            className="max-h-[70vh] w-full rounded-md bg-black object-contain"
          />
        )}
        {url && media.media_type === "video/mp4" && (
          // biome-ignore lint/a11y/useMediaCaption: camera timelapse without audio
          <video
            src={url}
            controls
            autoPlay
            loop
            className="max-h-[70vh] w-full rounded-md bg-black"
          />
        )}
        {content.data && media.media_type === MJPEG && (
          <MjpegPlayer blob={content.data} name={label(media)} />
        )}
        <div className="flex justify-between gap-2">
          {user?.is_superuser ? (
            <Button
              variant="outline"
              onClick={() => remove.mutate()}
              disabled={remove.isPending}
            >
              <Trash2 /> Delete
            </Button>
          ) : (
            <span />
          )}
          {url && (
            <Button asChild variant="outline">
              <a
                href={url}
                download={`${media.kind}-${media.camera_name}.${extension}`}
              >
                <Download /> Download
              </a>
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
