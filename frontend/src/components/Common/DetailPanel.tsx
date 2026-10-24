import { type ReactNode, useEffect, useRef, useState } from "react"
import { Badge } from "@/components/ui/badge"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"

export function DetailPanel({
  open,
  onOpenChange,
  title,
  description,
  children,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description: string
  children: ReactNode
}) {
  const trigger = useRef<HTMLElement | null>(null)
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        className="w-full overflow-y-auto sm:max-w-2xl"
        onOpenAutoFocus={() => {
          trigger.current =
            document.activeElement instanceof HTMLElement
              ? document.activeElement
              : null
        }}
        onCloseAutoFocus={(event) => {
          if (trigger.current?.isConnected) {
            event.preventDefault()
            trigger.current.focus()
          }
        }}
      >
        <SheetHeader>
          <SheetTitle>{title}</SheetTitle>
          <SheetDescription>{description}</SheetDescription>
        </SheetHeader>
        <div className="space-y-4 px-4 pb-6">{children}</div>
      </SheetContent>
    </Sheet>
  )
}

function useClock() {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  return now
}

export function LiveFeedback({
  updatedAt,
  fetching,
  error,
  interval,
  live,
}: {
  updatedAt: number
  fetching: boolean
  error: boolean
  interval: number
  live?: string
}) {
  const now = useClock()
  const age = updatedAt
    ? Math.max(0, Math.floor((now - updatedAt) / 1000))
    : null
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      <Badge variant={error ? "destructive" : "outline"}>
        {error
          ? "Refresh failed · data may be outdated"
          : live === "live"
            ? "Live"
            : `Auto-refresh · ${interval}s`}
      </Badge>
      <span role="status" aria-live="polite">
        {fetching ? "Refreshing…" : ""}
      </span>
      {age !== null && <span>Updated {age}s ago</span>}
      {live === "unauthorized" && <span role="alert">Live access expired</span>}
      {live === "reconnecting" && <span>Reconnecting to live updates</span>}
    </div>
  )
}

export function RetryCountdown({ at }: { at: number }) {
  const now = useClock()
  const remaining = Math.max(0, Math.ceil(at - now / 1000))
  return (
    <span>
      {remaining ? `Retry in ${remaining}s` : "Retry due · waiting for worker"}
    </span>
  )
}
