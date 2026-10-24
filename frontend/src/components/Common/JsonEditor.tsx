import type { ComponentProps } from "react"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"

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

export function JsonEditor({
  id,
  label,
  help,
  ...props
}: ComponentProps<typeof Textarea> & {
  id: string
  label: string
  help?: string
}) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Textarea
        className="min-h-56 font-mono text-sm"
        spellCheck={false}
        id={id}
        aria-describedby={help ? `${id}-help` : undefined}
        {...props}
      />
      {help && (
        <p id={`${id}-help`} className="text-sm text-muted-foreground">
          {help}
        </p>
      )}
    </div>
  )
}
