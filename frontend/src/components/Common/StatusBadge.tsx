import type { ComponentProps } from "react"
import { Badge } from "@/components/ui/badge"

export function StatusBadge({
  status,
  variant = "outline",
}: {
  status: string
  variant?: ComponentProps<typeof Badge>["variant"]
}) {
  return (
    <Badge
      variant={
        status === "failed" || status === "error" ? "destructive" : variant
      }
    >
      {status}
    </Badge>
  )
}
