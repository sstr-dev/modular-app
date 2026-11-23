import { useQuery } from "@tanstack/react-query"
import { ImageOff, ImagePlus, Star, Trash2 } from "lucide-react"
import { useRef, useState } from "react"
import { AssetsService, type ImagePublic } from "@/client"
import { assetsListImagesOptions } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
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
import { Skeleton } from "@/components/ui/skeleton"
import { useBlobUrl } from "@/hooks/useBlobUrl"
import { formatBytes } from "@/lib/utils"
import { useAssetMutation } from "./common"
import { prepareImage } from "./imageFiles"

export type ImageTarget = "asset" | "model"
export type AttachmentTarget =
  | ImageTarget
  | "license"
  | "contract"
  | "consumable"
  | "service"

function useImage(image: ImagePublic, thumbnail: boolean) {
  return useBlobUrl(
    ["asset-image", image.id, thumbnail],
    async (signal) =>
      (
        await AssetsService.getImageContent({
          path: { image_id: image.id },
          query: { thumbnail },
          responseType: "blob",
          signal,
        })
      ).data,
  )
}

function Thumbnail({
  image,
  onOpen,
}: {
  image: ImagePublic
  onOpen: () => void
}) {
  const { url, content } = useImage(image, true)
  const label = image.caption || image.filename
  return (
    <button
      type="button"
      onClick={onOpen}
      className="group relative aspect-square overflow-hidden rounded-md border bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      aria-label={`Open image ${label}`}
    >
      {url ? (
        <img
          src={url}
          alt={label}
          className="size-full object-cover transition-transform group-hover:scale-105"
        />
      ) : content.isError ? (
        <ImageOff className="m-auto size-6 text-muted-foreground" />
      ) : (
        <Skeleton className="size-full" />
      )}
      <span className="absolute top-1 left-1 flex gap-1">
        {image.is_primary && !image.inherited && (
          <Badge variant="brand" className="px-1">
            <Star className="size-3" aria-label="Primary image" />
          </Badge>
        )}
        {image.inherited && <Badge variant="secondary">model</Badge>}
      </span>
    </button>
  )
}

function ImageDialog({
  image,
  canEdit,
  onClose,
}: {
  image: ImagePublic
  canEdit: boolean
  onClose: () => void
}) {
  const confirm = useConfirm()
  const { url, content } = useImage(image, false)
  const [caption, setCaption] = useState(image.caption ?? "")
  const save = useAssetMutation(
    (primary: boolean) =>
      AssetsService.updateImage({
        path: { image_id: image.id },
        body: {
          caption: caption.trim() || null,
          is_primary: primary,
          sort_order: image.sort_order,
        },
      }),
    "Image saved",
    onClose,
  )
  const remove = useAssetMutation(
    () => AssetsService.deleteImage({ path: { image_id: image.id } }),
    "Image deleted",
    onClose,
  )
  const busy = save.isPending || remove.isPending
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose()
      }}
    >
      <DialogContent className="max-h-[95vh] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>{image.caption || image.filename}</DialogTitle>
          <DialogDescription>
            {[
              image.width && image.height
                ? `${image.width} × ${image.height}`
                : null,
              formatBytes(image.size_bytes),
              image.inherited ? "Image of the model" : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </DialogDescription>
        </DialogHeader>
        <QueryState
          pending={content.isPending}
          error={content.isError}
          loadingMessage="Loading image…"
          errorMessage="Could not load the image."
          onRetry={() => void content.refetch()}
        />
        {url && (
          <img
            src={url}
            alt={image.caption || image.filename}
            className="mx-auto max-h-[65vh] w-auto rounded-md object-contain"
          />
        )}
        {canEdit && (
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault()
              save.mutate(image.is_primary)
            }}
          >
            <div className="space-y-2">
              <Label htmlFor="image-caption">Caption</Label>
              <Input
                id="image-caption"
                value={caption}
                maxLength={255}
                onChange={(event) => setCaption(event.target.value)}
              />
            </div>
            <DialogFooter className="flex-wrap gap-2 sm:justify-between">
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                onClick={async () => {
                  if (
                    await confirm({
                      title: "Delete this image?",
                      confirmLabel: "Delete",
                      destructive: true,
                    })
                  )
                    remove.mutate(undefined)
                }}
              >
                <Trash2 /> Delete
              </Button>
              <div className="flex flex-wrap gap-2">
                {!image.is_primary && (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={busy}
                    onClick={() => save.mutate(true)}
                  >
                    <Star /> Make primary
                  </Button>
                )}
                <LoadingButton type="submit" loading={save.isPending}>
                  Save caption
                </LoadingButton>
              </div>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

/**
 * Images of an asset or model. Assets also show their model's images, which
 * are edited on the model.
 */
export function ImageGallery({
  target,
  targetId,
  canWrite,
}: {
  target: ImageTarget
  targetId: string
  canWrite: boolean
}) {
  const input = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState<ImagePublic | null>(null)
  const images = useQuery(
    assetsListImagesOptions({ path: { target, target_id: targetId } }),
  )
  const upload = useAssetMutation(async (files: File[]) => {
    for (const file of files) {
      const prepared = await prepareImage(file)
      await AssetsService.uploadImage({
        path: { target, target_id: targetId },
        body: {
          file: prepared.image,
          thumbnail: prepared.thumbnail,
          width: prepared.width,
          height: prepared.height,
        },
      })
    }
  }, "Images uploaded")
  const data = images.data?.data ?? []
  return (
    <div className="space-y-3">
      <QueryState
        pending={images.isPending}
        error={images.isError}
        loadingMessage="Loading images…"
        errorMessage="Could not load images."
        onRetry={() => void images.refetch()}
      />
      {images.data && data.length === 0 && (
        <p className="text-sm text-muted-foreground">No images yet.</p>
      )}
      {data.length > 0 && (
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
          {data.map((image) => (
            <Thumbnail
              key={image.id}
              image={image}
              onOpen={() => setOpen(image)}
            />
          ))}
        </div>
      )}
      {canWrite && (
        <>
          <input
            ref={input}
            type="file"
            accept="image/*"
            multiple
            hidden
            onChange={(event) => {
              const files = [...(event.target.files ?? [])]
              event.target.value = ""
              if (files.length) upload.mutate(files)
            }}
          />
          <LoadingButton
            variant="outline"
            size="sm"
            loading={upload.isPending}
            onClick={() => input.current?.click()}
          >
            <ImagePlus /> Add images
          </LoadingButton>
          <p className="text-xs text-muted-foreground">
            Photos are downsized and their location data removed before upload.
          </p>
        </>
      )}
      {open && (
        <ImageDialog
          image={open}
          canEdit={canWrite && !open.inherited}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  )
}
