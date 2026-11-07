import { ErrorNotice } from "@/components/Common/Notice"
import { cardVariants } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"

export type SkeletonShape = "lines" | "table" | "cards"

/**
 * Placeholder shown while data loads. The message stays available to screen
 * readers; sighted users see a skeleton shaped like the content to come.
 */
export function LoadingState({
  message,
  shape = "lines",
  rows,
}: {
  message: string
  shape?: SkeletonShape
  rows?: number
}) {
  return (
    <div role="status" aria-busy="true" className="w-full">
      <span className="sr-only">{message}</span>
      {shape === "table" ? (
        <div aria-hidden="true" className="space-y-3 rounded-md border p-4">
          <Skeleton className="h-4 w-1/3" />
          {Array.from({ length: rows ?? 5 }, (_, index) => (
            <Skeleton key={index} className="h-8 w-full" />
          ))}
        </div>
      ) : shape === "cards" ? (
        <div
          aria-hidden="true"
          className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3"
        >
          {Array.from({ length: rows ?? 3 }, (_, index) => (
            <div
              key={index}
              className={cardVariants({ className: "space-y-3 p-4" })}
            >
              <Skeleton className="h-5 w-1/2" />
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          ))}
        </div>
      ) : (
        <div aria-hidden="true" className="space-y-2">
          {Array.from({ length: rows ?? 3 }, (_, index) => (
            <Skeleton
              key={index}
              className={index % 3 === 2 ? "h-4 w-2/3" : "h-4 w-full"}
            />
          ))}
        </div>
      )}
    </div>
  )
}

// Render alongside cached content so a failed refresh never hides usable data.
export function QueryState({
  pending,
  error,
  loadingMessage,
  errorMessage,
  onRetry,
  skeleton = "lines",
  rows,
}: {
  pending: boolean
  error: boolean
  loadingMessage: string
  errorMessage: string
  onRetry?: () => void
  /** Shape of the loading placeholder. */
  skeleton?: SkeletonShape
  rows?: number
}) {
  return (
    <>
      {pending && (
        <LoadingState message={loadingMessage} shape={skeleton} rows={rows} />
      )}
      {error && <ErrorNotice onRetry={onRetry}>{errorMessage}</ErrorNotice>}
    </>
  )
}
