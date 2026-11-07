import { ChevronRight } from "lucide-react"
import type { ReactNode } from "react"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { cn } from "@/lib/utils"

/** Show/hide section with a consistent trigger; replaces raw <details>. */
export function Disclosure({
  summary,
  children,
  bordered = false,
  className,
  defaultOpen = false,
}: {
  summary: ReactNode
  children: ReactNode
  /** Draw a box around trigger and content (for lists of disclosures). */
  bordered?: boolean
  className?: string
  defaultOpen?: boolean
}) {
  return (
    <Collapsible
      defaultOpen={defaultOpen}
      className={cn(
        "group/disclosure text-sm",
        bordered && "rounded-md border",
        className,
      )}
    >
      <CollapsibleTrigger
        className={cn(
          "flex w-full items-center gap-2 rounded-md text-left outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring",
          bordered && "p-3 hover:no-underline hover:bg-muted/50",
        )}
      >
        <ChevronRight
          aria-hidden="true"
          className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/disclosure:rotate-90"
        />
        <span className="min-w-0 flex-1">{summary}</span>
      </CollapsibleTrigger>
      <CollapsibleContent className={cn("pt-2", bordered && "px-3 pb-3")}>
        {children}
      </CollapsibleContent>
    </Collapsible>
  )
}
