import type { ComponentProps } from "react"
import { Badge } from "@/components/ui/badge"

type BadgeVariant = NonNullable<ComponentProps<typeof Badge>["variant"]>

/** Status words used by jobs, workers, apps, plugins and printers. */
const statusVariants: Record<string, BadgeVariant> = {
  succeeded: "success",
  running: "info",
  active: "info",
  online: "success",
  enabled: "success",
  ready: "success",
  queued: "info",
  reserved: "info",
  scheduled: "info",
  retrying: "warning",
  stale: "warning",
  paused: "warning",
  failed: "danger",
  error: "danger",
  cancelled: "secondary",
  disabled: "secondary",
  offline: "secondary",
  unknown: "secondary",
}

export function statusVariant(status: string): BadgeVariant {
  return statusVariants[status.toLowerCase()] ?? "secondary"
}

export function StatusBadge({
  status,
  variant,
}: {
  status: string
  /** Overrides the color derived from the status. */
  variant?: BadgeVariant
}) {
  return <Badge variant={variant ?? statusVariant(status)}>{status}</Badge>
}
