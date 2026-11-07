import type { ComponentProps } from "react"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/**
 * Icon-only button: `label` is both its accessible name and a hover/focus
 * tooltip. Forwards all props and the ref, so it also works as an `asChild`
 * trigger (e.g. inside DropdownMenuTrigger).
 */
export function IconButton({
  label,
  tooltipSide,
  variant = "ghost",
  size = "icon",
  ...props
}: Omit<ComponentProps<typeof Button>, "aria-label"> & {
  label: string
  tooltipSide?: ComponentProps<typeof TooltipContent>["side"]
}) {
  return (
    <Tooltip delayDuration={300}>
      <TooltipTrigger asChild>
        <Button variant={variant} size={size} aria-label={label} {...props} />
      </TooltipTrigger>
      <TooltipContent side={tooltipSide}>{label}</TooltipContent>
    </Tooltip>
  )
}
