import type { LucideIcon } from "lucide-react"
import type { ReactNode } from "react"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import { cn } from "@/lib/utils"

/**
 * "Nothing here yet" placeholder. `compact` is for small spots inside panels;
 * the default suits a whole list or page section.
 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  compact = false,
  className,
}: {
  icon?: LucideIcon
  title: string
  description?: ReactNode
  /** Usually the button that creates the first item. */
  action?: ReactNode
  compact?: boolean
  className?: string
}) {
  return (
    <Empty
      className={cn(
        "border",
        compact && "gap-3 p-4 md:p-6 [&_[data-slot=empty-title]]:text-base",
        className,
      )}
    >
      <EmptyHeader>
        {Icon && (
          <EmptyMedia variant="icon">
            <Icon aria-hidden="true" />
          </EmptyMedia>
        )}
        <EmptyTitle>{title}</EmptyTitle>
        {description && <EmptyDescription>{description}</EmptyDescription>}
      </EmptyHeader>
      {action && <EmptyContent>{action}</EmptyContent>}
    </Empty>
  )
}
