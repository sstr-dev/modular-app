import { CircleAlert, Lock, TriangleAlert } from "lucide-react"
import type { ReactNode } from "react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"

type NoticeProps = {
  children: ReactNode
  title?: string
  className?: string
}

/** Something failed: a load, a save or a job. Optional retry action. */
export function ErrorNotice({
  children,
  title,
  className,
  onRetry,
}: NoticeProps & { onRetry?: () => void }) {
  return (
    <Alert variant="destructive" className={className}>
      <CircleAlert aria-hidden="true" />
      {title && <AlertTitle>{title}</AlertTitle>}
      <AlertDescription>
        <div>{children}</div>
        {onRetry && (
          <Button variant="outline" size="sm" onClick={onRetry}>
            Retry
          </Button>
        )}
      </AlertDescription>
    </Alert>
  )
}

/** Attention needed, but nothing is lost (conflicts, stale or local-only data). */
export function WarningNotice({ children, title, className }: NoticeProps) {
  return (
    <Alert variant="warning" className={className}>
      <TriangleAlert aria-hidden="true" />
      {title && <AlertTitle>{title}</AlertTitle>}
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  )
}

/** The current user may not see or use this page. */
export function AccessNotice({ children, title, className }: NoticeProps) {
  return (
    <Alert className={className}>
      <Lock aria-hidden="true" />
      {title && <AlertTitle>{title}</AlertTitle>}
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  )
}
