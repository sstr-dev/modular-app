import { Button } from "@/components/ui/button"

type PagerProps = {
  /** Zero-based page index. */
  page: number
  onPageChange: (page: number) => void
  /** Disables both buttons, e.g. while fetching or while a mutation runs. */
  busy?: boolean
  /** Accessible name of the navigation landmark. */
  label?: string
  /** Hide the pager when everything fits on the first page. */
  hideWhenSinglePage?: boolean
} & (
  | {
      /** Total number of records; enables "N items · Page X of Y". */
      count: number
      pageSize: number
      /** Plural noun for the summary, e.g. "printers". */
      noun?: string
      hasNext?: never
    }
  | {
      /** For endpoints without a total count. */
      hasNext: boolean
      count?: never
      pageSize?: never
      noun?: never
    }
)

/** Previous/next pagination for server-side paged lists. */
export function Pager(props: PagerProps) {
  const { page, onPageChange, busy = false, label = "Pagination" } = props
  const known = props.count !== undefined
  const pages = known ? Math.max(1, Math.ceil(props.count / props.pageSize)) : 0
  const hasNext = known ? page + 1 < pages : props.hasNext
  if (props.hideWhenSinglePage && page === 0 && !hasNext) return null
  return (
    <nav
      aria-label={label}
      className="flex flex-wrap items-center justify-between gap-3"
    >
      <p className="text-sm text-muted-foreground" aria-live="polite">
        {known
          ? `${props.count} ${props.noun ?? "items"} · Page ${page + 1} of ${pages}`
          : `Page ${page + 1}`}
      </p>
      <div className="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={page === 0 || busy}
          onClick={() => onPageChange(page - 1)}
        >
          Previous
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={!hasNext || busy}
          onClick={() => onPageChange(page + 1)}
        >
          Next
        </Button>
      </div>
    </nav>
  )
}
