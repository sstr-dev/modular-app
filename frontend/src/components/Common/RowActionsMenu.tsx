import { EllipsisVertical } from "lucide-react"
import { Fragment, type ReactNode } from "react"
import { IconButton } from "@/components/Common/IconButton"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

export type RowAction = {
  label: string
  icon?: ReactNode
  /** Runs after the menu closed, so it may open a dialog or confirmation. */
  onSelect?: () => void
  /** Opens a link instead (e.g. in another app). */
  href?: string
  disabled?: boolean
  /** Shown in red and placed last, after a separator. */
  destructive?: boolean
  /** Section heading shown above this action (starts a new group). */
  group?: string
  hidden?: boolean
}

/**
 * Row actions behind a ⋮ button (like the user list). Destructive actions
 * always come last, separated from the others. Renders nothing without
 * visible actions.
 */
export function RowActionsMenu({
  label,
  actions,
}: {
  /** Accessible name of the trigger, e.g. "Actions for spool 7". */
  label: string
  actions: RowAction[]
}) {
  const visible = actions.filter((action) => !action.hidden)
  if (!visible.length) return null
  const ordered = [
    ...visible.filter((action) => !action.destructive),
    ...visible.filter((action) => action.destructive),
  ]
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <IconButton label={label}>
          <EllipsisVertical />
        </IconButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {ordered.map((action, index) => {
          const previous = ordered[index - 1]
          const separate =
            index > 0 &&
            (action.group !== undefined ||
              (action.destructive && !previous?.destructive))
          const item = action.href ? (
            <DropdownMenuItem asChild disabled={action.disabled}>
              <a href={action.href} target="_blank" rel="noreferrer">
                {action.icon}
                {action.label}
              </a>
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem
              variant={action.destructive ? "destructive" : "default"}
              disabled={action.disabled}
              onSelect={action.onSelect}
            >
              {action.icon}
              {action.label}
            </DropdownMenuItem>
          )
          return (
            <Fragment key={`${action.group ?? ""}-${action.label}`}>
              {separate && <DropdownMenuSeparator />}
              {action.group && (
                <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
                  {action.group}
                </DropdownMenuLabel>
              )}
              {item}
            </Fragment>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
