import type { ComponentProps } from "react"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"

export function parseJson(value: string, objectOnly = false) {
  const parsed = JSON.parse(value, (_key, item: unknown) => {
    if (typeof item === "number" && !Number.isFinite(item))
      throw new Error("Use finite JSON numbers.")
    return item
  })
  if (
    objectOnly &&
    (!parsed || Array.isArray(parsed) || typeof parsed !== "object")
  )
    throw new Error("Configuration must be a JSON object.")
  return parsed
}

/** Returns a readable parse error for `value`, or "" when it is valid. */
export function jsonError(value: string, objectOnly = false): string {
  if (!value.trim()) return ""
  try {
    parseJson(value, objectOnly)
    return ""
  } catch (cause) {
    if (cause instanceof SyntaxError) return `Invalid JSON: ${cause.message}`
    return cause instanceof Error ? cause.message : "Invalid JSON."
  }
}

export function JsonEditor({
  id,
  label,
  help,
  error,
  validate = false,
  className,
  value,
  ...props
}: ComponentProps<typeof Textarea> & {
  id: string
  label: string
  help?: string
  /** Error from the caller, e.g. after a failed submit. Shown below the field. */
  error?: string
  /** Validate while typing; "object" also requires a JSON object. */
  validate?: boolean | "object"
}) {
  const live =
    validate && typeof value === "string"
      ? jsonError(value, validate === "object")
      : ""
  const message = error || live
  const describedBy =
    [help && `${id}-help`, message && `${id}-error`]
      .filter(Boolean)
      .join(" ") || undefined
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Textarea
        className={cn("min-h-56 font-mono text-sm", className)}
        spellCheck={false}
        id={id}
        value={value}
        aria-invalid={message ? true : undefined}
        aria-describedby={describedBy}
        {...props}
      />
      {help && (
        <p id={`${id}-help`} className="text-sm text-muted-foreground">
          {help}
        </p>
      )}
      {message && (
        <p
          id={`${id}-error`}
          // Submit errors interrupt; live typing feedback is announced politely.
          role={error ? "alert" : undefined}
          aria-live={error ? undefined : "polite"}
          className="text-sm text-destructive"
        >
          {message}
        </p>
      )}
    </div>
  )
}
