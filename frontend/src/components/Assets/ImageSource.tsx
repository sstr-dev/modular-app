import { useMutation } from "@tanstack/react-query"
import { AxiosError } from "axios"
import { ImagePlus, Link2 } from "lucide-react"
import { type ReactNode, useEffect, useId, useRef, useState } from "react"
import { AssetsService } from "@/client"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { cn } from "@/lib/utils"
import { handleError } from "@/utils"

const isUrl = (text: string) => /^https?:\/\/\S+$/i.test(text.trim())

const imageFiles = (list: FileList | null | undefined) =>
  [...(list ?? [])].filter((file) => file.type.startsWith("image/"))

function nameFromUrl(url: string, type: string) {
  const last = new URL(url).pathname.split("/").filter(Boolean).at(-1)
  return last?.includes(".") ? last : `image.${type.split("/")[1] ?? "jpg"}`
}

/** Loads an image from a web address through the backend (CORS, SSRF check). */
async function loadUrl(url: string): Promise<File> {
  let blob: Blob
  try {
    blob = (
      await AssetsService.fetchImage({
        body: { url: url.trim() },
        responseType: "blob",
      })
    ).data as Blob
  } catch (error) {
    // With responseType "blob" the error body is a Blob too: surface `detail`.
    const data = error instanceof AxiosError ? error.response?.data : null
    if (data instanceof Blob) {
      const detail = await data
        .text()
        .then((text) => (JSON.parse(text) as { detail?: unknown }).detail)
        .catch(() => undefined)
      if (typeof detail === "string") throw new Error(detail)
    }
    throw error
  }
  return new File([blob], nameFromUrl(url.trim(), blob.type), {
    type: blob.type,
  })
}

const editable = (target: EventTarget | null) =>
  target instanceof HTMLElement &&
  (target.isContentEditable ||
    ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))

/**
 * Where images come from: choose files, drop them (also images dragged from
 * another browser tab), paste from the clipboard or load a web address.
 * Pasting works while the focus is not in a text field of the same page or
 * dialog. `onFiles` gets the raw files (callers downsize them).
 */
export function ImageSource({
  onFiles,
  multiple = false,
  pending = false,
  label,
  children,
}: {
  onFiles: (files: File[]) => void
  multiple?: boolean
  pending?: boolean
  /** Text of the file button, e.g. "Add images" or "Upload logo". */
  label: string
  /** Extra buttons next to the file button. */
  children?: ReactNode
}) {
  const id = useId()
  const zone = useRef<HTMLFieldSetElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [urlOpen, setUrlOpen] = useState(false)
  const [url, setUrl] = useState("")
  const { showErrorToast } = useCustomToast()
  const fromUrl = useMutation({
    mutationFn: loadUrl,
    onSuccess: (file) => {
      setUrl("")
      setUrlOpen(false)
      onFiles([file])
    },
    onError: handleError.bind(showErrorToast),
  })
  const take = (files: File[]) => {
    if (!files.length) return
    onFiles(multiple ? files : files.slice(0, 1))
  }
  const accept = (data: DataTransfer | null) => {
    const files = imageFiles(data?.files)
    if (files.length) return take(files)
    const text =
      data?.getData("text/uri-list").split("\n")[0] ||
      data?.getData("text/plain") ||
      ""
    if (isUrl(text)) fromUrl.mutate(text)
  }
  const latest = useRef({ take })
  latest.current = { take }
  // Paste anywhere on the page (or in the same dialog), not into text fields.
  useEffect(() => {
    const onPaste = (event: ClipboardEvent) => {
      const own = zone.current
      if (!own || editable(event.target) || own.contains(event.target as Node))
        return
      const target = event.target instanceof Element ? event.target : null
      const targetDialog = target?.closest('[role="dialog"]')
      const ownDialog = own.closest('[role="dialog"]')
      if (targetDialog !== ownDialog && targetDialog?.contains(own) !== true)
        return
      const files = imageFiles(event.clipboardData?.files)
      if (!files.length) return
      event.preventDefault()
      latest.current.take(files)
    }
    document.addEventListener("paste", onPaste)
    return () => document.removeEventListener("paste", onPaste)
  }, [])
  const busy = pending || fromUrl.isPending
  return (
    <fieldset
      ref={zone}
      aria-label={label}
      // biome-ignore lint/a11y/noNoninteractiveTabindex: focus target for pasting
      tabIndex={0}
      className={cn(
        "min-w-0 space-y-2 rounded-md border border-dashed p-3 outline-none focus-visible:ring-2 focus-visible:ring-ring",
        over && "border-primary bg-primary/5",
      )}
      onDragOver={(event) => {
        event.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        event.preventDefault()
        setOver(false)
        accept(event.dataTransfer)
      }}
      onPaste={(event) => {
        if (editable(event.target)) return
        event.preventDefault()
        accept(event.clipboardData)
      }}
    >
      <input
        ref={input}
        type="file"
        accept="image/*"
        multiple={multiple}
        hidden
        onChange={(event) => {
          const files = imageFiles(event.target.files)
          event.target.value = ""
          take(files)
        }}
      />
      <div className="flex flex-wrap items-center gap-2">
        <LoadingButton
          type="button"
          variant="outline"
          size="sm"
          loading={busy}
          onClick={() => input.current?.click()}
        >
          <ImagePlus /> {label}
        </LoadingButton>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-expanded={urlOpen}
          onClick={() => setUrlOpen((open) => !open)}
        >
          <Link2 /> From address
        </Button>
        {children}
      </div>
      {urlOpen && (
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor={`${id}-url`} className="sr-only">
            Image address
          </label>
          <Input
            id={`${id}-url`}
            type="url"
            className="min-w-0 flex-1"
            placeholder="https://…/photo.jpg"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault()
                if (isUrl(url)) fromUrl.mutate(url)
              }
            }}
          />
          <LoadingButton
            type="button"
            size="sm"
            loading={fromUrl.isPending}
            disabled={!isUrl(url)}
            onClick={() => fromUrl.mutate(url)}
          >
            Load
          </LoadingButton>
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        Drop {multiple ? "images" : "an image"} here, paste with Ctrl+V or load
        from a public address. Photos are downsized and their location data
        removed before upload.
      </p>
    </fieldset>
  )
}
