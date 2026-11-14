import { CheckIcon, ChevronsUpDownIcon, PlusIcon } from "lucide-react"
import { useState } from "react"
import { Badge } from "@/components/ui/badge"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
} from "@/components/ui/command"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { cn } from "@/lib/utils"
import type { SearchableOption } from "./SearchableSelect"

/**
 * Multiple choice with a search field for long or dynamic lists (same
 * Popover + Command pattern as SearchableSelect). Selected values show as
 * badges in the trigger; selection order follows `options`, unknown values
 * (e.g. no longer offered) are kept and listed first. `allowCustom` adds the
 * search text as a value. Short fixed lists should keep checkboxes.
 */
export function MultiSearchableSelect({
  id,
  values,
  onValuesChange,
  options,
  placeholder = "Select…",
  searchPlaceholder = "Search…",
  emptyMessage = "No matches.",
  allowCustom = false,
  maxBadges = 4,
  disabled,
  className,
  "aria-label": ariaLabel,
  "aria-invalid": ariaInvalid,
  "aria-describedby": ariaDescribedBy,
}: {
  id?: string
  values: string[]
  onValuesChange: (values: string[]) => void
  options: SearchableOption[]
  placeholder?: string
  searchPlaceholder?: string
  emptyMessage?: string
  /** Offer "Add …" for search text that matches no option. */
  allowCustom?: boolean
  /** Badges shown in the trigger before "+N". */
  maxBadges?: number
  disabled?: boolean
  className?: string
  "aria-label"?: string
  "aria-invalid"?: boolean
  "aria-describedby"?: string
}) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState("")
  const listId = id ? `${id}-options` : undefined
  const selected = new Set(values)
  const known = new Set(options.map((option) => option.value))
  // Values without an option stay visible and removable.
  const all: SearchableOption[] = [
    ...values
      .filter((value) => !known.has(value))
      .map((value) => ({ value, label: value })),
    ...options,
  ]
  const label = new Map(all.map((option) => [option.value, option]))
  const ordered = all
    .map((option) => option.value)
    .filter((value) => selected.has(value))
  const toggle = (value: string) => {
    const next = new Set(selected)
    if (next.has(value)) next.delete(value)
    else next.add(value)
    const order = [...all.map((option) => option.value), value]
    onValuesChange([...new Set(order)].filter((item) => next.has(item)))
  }
  const custom = search.trim()
  const canAdd =
    allowCustom &&
    custom !== "" &&
    !all.some(
      (option) =>
        option.value.toLowerCase() === custom.toLowerCase() ||
        option.label.toLowerCase() === custom.toLowerCase(),
    )
  return (
    // Modal so the search field keeps focus inside dialogs' focus traps.
    <Popover
      open={open}
      onOpenChange={(value) => {
        setOpen(value)
        if (!value) setSearch("")
      }}
      modal
    >
      <PopoverTrigger asChild>
        <button
          id={id}
          type="button"
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-label={ariaLabel}
          aria-invalid={ariaInvalid}
          aria-describedby={ariaDescribedBy}
          disabled={disabled}
          data-slot="multi-searchable-select"
          className={cn(
            "border-input dark:bg-input/30 flex min-h-9 w-full min-w-0 items-center justify-between gap-2 rounded-md border bg-transparent px-3 py-1 text-left text-base shadow-xs transition-[color,box-shadow] outline-none disabled:cursor-not-allowed disabled:opacity-50 md:text-sm",
            "focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px]",
            "aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 aria-invalid:border-destructive",
            className,
          )}
        >
          {ordered.length ? (
            <span className="flex min-w-0 flex-wrap items-center gap-1">
              {ordered.slice(0, maxBadges).map((value) => (
                <Badge
                  key={value}
                  variant="secondary"
                  className="max-w-48 truncate"
                >
                  {label.get(value)?.label ?? value}
                </Badge>
              ))}
              {ordered.length > maxBadges && (
                <span className="text-muted-foreground text-xs">
                  +{ordered.length - maxBadges}
                </span>
              )}
            </span>
          ) : (
            <span className="text-muted-foreground truncate">
              {placeholder}
            </span>
          )}
          <ChevronsUpDownIcon
            aria-hidden="true"
            className="size-4 shrink-0 opacity-50"
          />
        </button>
      </PopoverTrigger>
      <PopoverContent
        className="w-(--radix-popover-trigger-width) min-w-64 p-0"
        align="start"
      >
        <Command>
          <CommandInput
            placeholder={searchPlaceholder}
            value={search}
            onValueChange={setSearch}
          />
          <CommandList id={listId} aria-multiselectable="true">
            {!canAdd && <CommandEmpty>{emptyMessage}</CommandEmpty>}
            {canAdd && (
              <CommandGroup>
                <CommandItem
                  // Always shown while the text matches no option.
                  value={`\u0001add\u0000${custom}`}
                  keywords={[custom]}
                  onSelect={() => {
                    toggle(custom)
                    setSearch("")
                  }}
                >
                  <PlusIcon aria-hidden="true" />
                  Add “{custom}”
                </CommandItem>
              </CommandGroup>
            )}
            <CommandGroup>
              {all.map((option) => (
                <CommandItem
                  key={option.value}
                  // cmdk filters on `value` and `keywords`; values must be unique.
                  value={`${option.label}\u0000${option.value}`}
                  keywords={[
                    ...(option.description ? [option.description] : []),
                    ...(option.keywords ?? []),
                  ]}
                  disabled={option.disabled}
                  onSelect={() => toggle(option.value)}
                >
                  {option.icon}
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{option.label}</span>
                    {option.description && (
                      <span className="text-muted-foreground block truncate text-xs">
                        {option.description}
                      </span>
                    )}
                  </span>
                  <CheckIcon
                    aria-hidden="true"
                    className={cn(
                      "ml-auto size-4",
                      selected.has(option.value) ? "opacity-100" : "opacity-0",
                    )}
                  />
                </CommandItem>
              ))}
            </CommandGroup>
            {values.length > 0 && (
              <>
                <CommandSeparator />
                <CommandGroup>
                  <CommandItem
                    value={"\u0001clear"}
                    onSelect={() => onValuesChange([])}
                    className="justify-center text-center"
                  >
                    Clear selection
                  </CommandItem>
                </CommandGroup>
              </>
            )}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
