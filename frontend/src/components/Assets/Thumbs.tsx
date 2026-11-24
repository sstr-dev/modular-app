import { Boxes, Building2 } from "lucide-react"
import { AssetsService } from "@/client"
import { useBlobUrl } from "@/hooks/useBlobUrl"
import { cn } from "@/lib/utils"

const box = "size-9 shrink-0 overflow-hidden rounded-md border bg-muted"

function Placeholder({
  company,
  className,
}: {
  company?: boolean
  className?: string
}) {
  const Icon = company ? Building2 : Boxes
  return (
    <span className={cn(box, "flex items-center justify-center", className)}>
      <Icon className="size-4 text-muted-foreground" aria-hidden="true" />
    </span>
  )
}

/** Small thumbnail of an asset image for lists. */
export function AssetThumb({
  imageId,
  className,
}: {
  imageId?: string | null
  className?: string
}) {
  const { url } = useBlobUrl(
    ["asset-image", imageId, true],
    async (signal) =>
      (
        await AssetsService.getImageContent({
          path: { image_id: imageId ?? "" },
          query: { thumbnail: true },
          responseType: "blob",
          signal,
        })
      ).data,
    !!imageId,
  )
  if (!url) return <Placeholder className={className} />
  return <img src={url} alt="" className={cn(box, "object-cover", className)} />
}

/** Company logo (or a placeholder); `refreshAssets` reloads changed logos. */
export function CompanyLogo({
  companyId,
  hasLogo,
  className,
}: {
  companyId: string
  hasLogo: boolean
  className?: string
}) {
  const { url } = useBlobUrl(
    ["company-logo", companyId],
    async (signal) =>
      (
        await AssetsService.getLogo({
          path: { company_id: companyId },
          responseType: "blob",
          signal,
        })
      ).data,
    hasLogo,
  )
  if (!url || !hasLogo) return <Placeholder company />
  return (
    <img
      src={url}
      alt=""
      className={cn(box, "bg-white object-contain p-0.5", className)}
    />
  )
}
