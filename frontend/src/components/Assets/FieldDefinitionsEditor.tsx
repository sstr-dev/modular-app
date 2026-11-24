import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react"
import { useId } from "react"
import { IconButton } from "@/components/Common/IconButton"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import type { FieldDefinition } from "./common"
import { FieldInput, usedGroups } from "./ExtraFields"

const fieldTypes: Record<FieldDefinition["type"], string> = {
  text: "Text",
  number: "Number",
  bool: "Yes/No",
  date: "Date",
  select: "Choice",
  multiselect: "Multiple choice",
  url: "Link (URL)",
}

const withOptions = (type: FieldDefinition["type"]) =>
  type === "select" || type === "multiselect"

/** Lowercase key from a label: "IEEE address" → "ieee_address". */
export function fieldKey(label: string) {
  const key = label
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^[^a-z]+|_+$/g, "")
  return key.slice(0, 64) || "field"
}

const cleanOptions = (options: string[]) => [
  ...new Set(options.map((option) => option.trim()).filter(Boolean)),
]

/** Default that still fits the (cleaned) options, else none. */
function cleanDefault(item: FieldDefinition, options: string[]) {
  const value = item.default
  if (item.type === "select")
    return typeof value === "string" && options.includes(value) ? value : null
  if (item.type === "multiselect") {
    const kept = Array.isArray(value)
      ? value.filter((entry) => options.includes(entry))
      : []
    return kept.length ? kept : null
  }
  return value ?? null
}

/** Trim options, drop empty or repeated ones and defaults that no longer fit. */
export const cleanDefinitions = (value: FieldDefinition[]) =>
  value.map((item) => {
    const options = cleanOptions(item.options)
    return {
      ...item,
      label: item.label.trim(),
      options,
      default: cleanDefault(item, options),
    }
  })

/** Default value editor; Yes/No needs a third state for "no default". */
function DefaultInput({
  id,
  item,
  onChange,
}: {
  id: string
  item: FieldDefinition
  onChange: (value: unknown) => void
}) {
  if (item.type === "bool")
    return (
      <NativeSelect
        id={id}
        value={
          item.default === true ? "yes" : item.default === false ? "no" : ""
        }
        onChange={(event) =>
          onChange(
            event.target.value === "" ? null : event.target.value === "yes",
          )
        }
      >
        <option value="">No default</option>
        <option value="yes">Yes</option>
        <option value="no">No</option>
      </NativeSelect>
    )
  return (
    <FieldInput
      id={id}
      definition={{ ...item, options: cleanOptions(item.options) }}
      value={item.default}
      onChange={(value) => onChange(value ?? null)}
    />
  )
}

export const emptyField = (): FieldDefinition => ({
  key: "",
  label: "",
  type: "text",
  required: false,
  options: [],
  unit: null,
  help: null,
  default: null,
  group: null,
})

/**
 * Edits custom field definitions (asset types and field sets). Keys are
 * derived from the label until edited; they are what the values are stored
 * under, so renaming a key orphans existing values.
 */
export function FieldDefinitionsEditor({
  value,
  onChange,
}: {
  value: FieldDefinition[]
  onChange: (value: FieldDefinition[]) => void
}) {
  const base = useId()
  const groups = usedGroups(value)
  const update = (index: number, patch: Partial<FieldDefinition>) =>
    onChange(
      value.map((item, at) => (at === index ? { ...item, ...patch } : item)),
    )
  const move = (index: number, by: number) => {
    const next = [...value]
    const [item] = next.splice(index, 1)
    next.splice(index + by, 0, item)
    onChange(next)
  }
  return (
    <div className="space-y-3">
      {value.length === 0 && (
        <p className="text-sm text-muted-foreground">
          No custom fields yet. Add fields for details that differ per type,
          e.g. the protocol of an IoT device or the panel size of a monitor.
        </p>
      )}
      {value.map((item, index) => {
        const id = `${base}-${index}`
        const name = item.label || `Field ${index + 1}`
        return (
          <fieldset
            key={id}
            className="grid gap-3 rounded-md border p-3 sm:grid-cols-6"
            aria-label={name}
          >
            <div className="space-y-1 sm:col-span-3">
              <Label htmlFor={`${id}-label`}>Label</Label>
              <Input
                id={`${id}-label`}
                value={item.label}
                maxLength={128}
                onChange={(event) => {
                  const label = event.target.value
                  const automatic =
                    !item.key || item.key === fieldKey(item.label)
                  update(index, {
                    label,
                    ...(automatic ? { key: fieldKey(label) } : {}),
                  })
                }}
              />
            </div>
            <div className="space-y-1 sm:col-span-2">
              <Label htmlFor={`${id}-key`}>Key</Label>
              <Input
                id={`${id}-key`}
                value={item.key}
                maxLength={64}
                pattern="[a-z][a-z0-9_]*"
                className="font-mono"
                onChange={(event) => update(index, { key: event.target.value })}
              />
            </div>
            <div className="flex items-end justify-end gap-1">
              <IconButton
                label={`Move ${name} up`}
                disabled={index === 0}
                onClick={() => move(index, -1)}
              >
                <ArrowUp />
              </IconButton>
              <IconButton
                label={`Move ${name} down`}
                disabled={index === value.length - 1}
                onClick={() => move(index, 1)}
              >
                <ArrowDown />
              </IconButton>
              <IconButton
                label={`Remove ${name}`}
                onClick={() => onChange(value.filter((_, at) => at !== index))}
              >
                <Trash2 />
              </IconButton>
            </div>
            <div className="space-y-1 sm:col-span-2">
              <Label htmlFor={`${id}-type`}>Type</Label>
              <NativeSelect
                id={`${id}-type`}
                value={item.type}
                onChange={(event) => {
                  const type = event.target.value as FieldDefinition["type"]
                  update(index, {
                    type,
                    options: withOptions(type) ? item.options : [],
                    unit: type === "number" ? item.unit : null,
                    default: null,
                  })
                }}
              >
                {Object.entries(fieldTypes).map(([type, label]) => (
                  <option key={type} value={type}>
                    {label}
                  </option>
                ))}
              </NativeSelect>
            </div>
            {item.type === "number" && (
              <div className="space-y-1 sm:col-span-2">
                <Label htmlFor={`${id}-unit`}>Unit</Label>
                <Input
                  id={`${id}-unit`}
                  value={item.unit ?? ""}
                  maxLength={16}
                  placeholder="e.g. W, GB"
                  onChange={(event) =>
                    update(index, { unit: event.target.value || null })
                  }
                />
              </div>
            )}
            <div className="flex items-end gap-2 pb-2 sm:col-span-2">
              <Checkbox
                id={`${id}-required`}
                checked={item.required}
                onCheckedChange={(checked) =>
                  update(index, { required: checked === true })
                }
              />
              <Label htmlFor={`${id}-required`} className="font-normal">
                Required
              </Label>
            </div>
            {withOptions(item.type) && (
              <div className="space-y-1 sm:col-span-6">
                <Label htmlFor={`${id}-options`}>Options</Label>
                <Textarea
                  id={`${id}-options`}
                  rows={3}
                  value={item.options.join("\n")}
                  placeholder={"Zigbee\nMatter\nThread"}
                  aria-describedby={`${id}-options-help`}
                  onChange={(event) =>
                    update(index, { options: event.target.value.split("\n") })
                  }
                />
                <p
                  id={`${id}-options-help`}
                  className="text-xs text-muted-foreground"
                >
                  One option per line.
                </p>
              </div>
            )}
            <div className="space-y-1 sm:col-span-3">
              <Label htmlFor={`${id}-default`}>Default value</Label>
              <DefaultInput
                id={`${id}-default`}
                item={item}
                onChange={(value) => update(index, { default: value })}
              />
            </div>
            <div className="space-y-1 sm:col-span-3">
              <Label htmlFor={`${id}-group`}>Section</Label>
              <Input
                id={`${id}-group`}
                list={`${base}-groups`}
                value={item.group ?? ""}
                maxLength={64}
                placeholder="e.g. Hardware, Network (groups the form)"
                onChange={(event) =>
                  update(index, { group: event.target.value || null })
                }
              />
            </div>
            <div className="space-y-1 sm:col-span-3">
              <Label htmlFor={`${id}-help`}>Help text</Label>
              <Input
                id={`${id}-help`}
                value={item.help ?? ""}
                maxLength={500}
                onChange={(event) =>
                  update(index, { help: event.target.value || null })
                }
              />
            </div>
          </fieldset>
        )
      })}
      <datalist id={`${base}-groups`}>
        {groups.map((group) => (
          <option key={group} value={group} />
        ))}
      </datalist>
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() =>
          onChange([
            ...value,
            { ...emptyField(), group: value.at(-1)?.group ?? null },
          ])
        }
      >
        <Plus /> Add field
      </Button>
    </div>
  )
}
