import { useEffect, useId, useRef } from "react"
import { MultiSearchableSelect } from "@/components/Common/MultiSearchableSelect"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Field,
  FieldDescription,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"
import {
  type ExtraFields,
  type FieldDefinition,
  type FieldSetEntity,
  useFieldSet,
} from "./common"

/** Keep only values of currently defined fields (the API rejects others). */
export function pickDefined(
  definitions: FieldDefinition[],
  values: ExtraFields | undefined,
): ExtraFields {
  const result: ExtraFields = {}
  for (const definition of definitions) {
    const value = values?.[definition.key]
    if (value !== undefined && value !== null && value !== "")
      result[definition.key] = value
  }
  return result
}

const isEmpty = (value: unknown) =>
  value === undefined ||
  value === null ||
  value === "" ||
  (Array.isArray(value) && value.length === 0)

/**
 * Starting values for empty fields, as the backend fills them on save: the
 * model's defaults (`fallback`) first, then each field's own default.
 */
export function defaultValues(
  definitions: FieldDefinition[],
  fallback?: ExtraFields,
): ExtraFields {
  const result: ExtraFields = {}
  for (const definition of definitions) {
    const value = isEmpty(fallback?.[definition.key])
      ? definition.default
      : fallback?.[definition.key]
    if (!isEmpty(value)) result[definition.key] = value
  }
  return result
}

/**
 * Swap prefilled defaults for new ones (e.g. after choosing another model)
 * while keeping everything the user typed: a value counts as untouched when
 * it is empty or still equals the previous default.
 */
export function replaceDefaults(
  values: ExtraFields,
  previous: ExtraFields,
  next: ExtraFields,
): ExtraFields {
  const result = { ...values }
  for (const key of new Set([...Object.keys(previous), ...Object.keys(next)])) {
    const untouched =
      isEmpty(values[key]) ||
      JSON.stringify(values[key]) === JSON.stringify(previous[key])
    if (!untouched) continue
    if (isEmpty(next[key])) delete result[key]
    else result[key] = next[key]
  }
  return result
}

/**
 * Keeps prefilled defaults in a form's custom fields in sync with the current
 * definitions (and model defaults): empty fields show what the backend fills
 * in on save; switching type or model swaps untouched prefills only.
 */
export function usePrefilledDefaults(
  definitions: FieldDefinition[],
  fallback: ExtraFields | undefined,
  get: () => ExtraFields,
  set: (values: ExtraFields) => void,
) {
  const key = JSON.stringify(defaultValues(definitions, fallback))
  const prefilled = useRef<ExtraFields>({})
  const access = useRef({ get, set })
  access.current = { get, set }
  useEffect(() => {
    const next = JSON.parse(key) as ExtraFields
    access.current.set(
      replaceDefaults(access.current.get(), prefilled.current, next),
    )
    prefilled.current = next
  }, [key])
}

/**
 * Fields in display order: without category first, then one entry per
 * category in the order it first appears (mirrors `grouped` in
 * backend/app/modules/assets/fields.py).
 */
export function groupFields(
  definitions: FieldDefinition[],
): { group: string | null; fields: FieldDefinition[] }[] {
  const groups = new Map<string | null, FieldDefinition[]>([[null, []]])
  for (const definition of definitions) {
    const group = definition.group?.trim() || null
    groups.set(group, [...(groups.get(group) ?? []), definition])
  }
  return [...groups.entries()]
    .filter(([, fields]) => fields.length)
    .map(([group, fields]) => ({ group, fields }))
}

/** Categories already used, for the suggestions in the field editor. */
export function usedGroups(definitions: FieldDefinition[]) {
  return [
    ...new Set(
      definitions
        .map((definition) => definition.group?.trim())
        .filter((group): group is string => Boolean(group)),
    ),
  ]
}

/** Custom field values of a record, grouped by category (detail views). */
export function ExtraFieldsView({
  definitions,
  values,
}: {
  definitions: FieldDefinition[]
  values: ExtraFields
}) {
  return (
    <div className="space-y-4">
      {groupFields(definitions).map(({ group, fields }) => (
        <div key={group ?? ""} className="space-y-2">
          {group && (
            <h3 className="text-sm font-medium text-muted-foreground">
              {group}
            </h3>
          )}
          <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
            {fields.map((definition) => (
              <div key={definition.key}>
                <dt className="text-muted-foreground">{definition.label}</dt>
                <dd className="break-words">
                  {definition.type === "url" &&
                  typeof values[definition.key] === "string" ? (
                    <a
                      href={values[definition.key] as string}
                      target="_blank"
                      rel="noreferrer"
                      className="underline-offset-4 hover:underline"
                    >
                      {values[definition.key] as string}
                    </a>
                  ) : (
                    formatExtraValue(definition, values[definition.key])
                  )}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
    </div>
  )
}

/** "Custom fields" heading and values of a field set (detail panels). */
export function CustomFieldsSection({
  entity,
  values,
}: {
  entity: FieldSetEntity
  values: ExtraFields
}) {
  const definitions = useFieldSet(entity)
  if (!definitions.length) return null
  return (
    <>
      <h3 className="font-medium">Custom fields</h3>
      <ExtraFieldsView definitions={definitions} values={values} />
    </>
  )
}

/** Readable value for detail views. */
export function formatExtraValue(
  definition: FieldDefinition,
  value: unknown,
): string {
  if (value === undefined || value === null || value === "") return "—"
  if (definition.type === "bool") return value ? "Yes" : "No"
  if (Array.isArray(value)) return value.join(", ")
  const text = String(value)
  return definition.unit ? `${text} ${definition.unit}` : text
}

/** One input matching the field type (also used for editing a default). */
export function FieldInput({
  id,
  definition,
  value,
  onChange,
  describedBy,
}: {
  id: string
  definition: FieldDefinition
  value: unknown
  onChange: (value: unknown) => void
  describedBy?: string
}) {
  const shared = { id, "aria-describedby": describedBy }
  switch (definition.type) {
    case "bool":
      return (
        <Checkbox
          {...shared}
          checked={value === true}
          onCheckedChange={(next) => onChange(next === true)}
        />
      )
    case "select":
      return (
        <NativeSelect
          {...shared}
          value={typeof value === "string" ? value : ""}
          onChange={(event) => onChange(event.target.value || undefined)}
        >
          <option value="">—</option>
          {definition.options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </NativeSelect>
      )
    case "multiselect":
      return (
        <MultiSearchableSelect
          {...shared}
          values={Array.isArray(value) ? (value as string[]) : []}
          onValuesChange={(next) => onChange(next.length ? next : undefined)}
          options={definition.options.map((option) => ({
            value: option,
            label: option,
          }))}
        />
      )
    case "number":
      return (
        <Input
          {...shared}
          type="number"
          step="any"
          value={typeof value === "number" ? value : ""}
          onChange={(event) =>
            onChange(
              event.target.value === ""
                ? undefined
                : event.target.valueAsNumber,
            )
          }
        />
      )
    default:
      return (
        <Input
          {...shared}
          type={
            definition.type === "date"
              ? "date"
              : definition.type === "url"
                ? "url"
                : "text"
          }
          maxLength={definition.type === "date" ? undefined : 2000}
          value={typeof value === "string" ? value : ""}
          onChange={(event) => onChange(event.target.value || undefined)}
        />
      )
  }
}

/**
 * Inputs for `extra_fields` of one asset type or field set. The backend
 * validates the values; this only renders a matching control per type.
 */
export function ExtraFieldsInputs({
  definitions,
  values,
  onChange,
  legend = "Custom fields",
}: {
  definitions: FieldDefinition[]
  values: ExtraFields
  onChange: (values: ExtraFields) => void
  legend?: string
}) {
  const base = useId()
  if (!definitions.length) return null
  const renderField = (definition: FieldDefinition) => {
    const id = `${base}-${definition.key}`
    const describedBy = definition.help ? `${id}-help` : undefined
    const label = `${definition.label}${definition.unit ? ` (${definition.unit})` : ""}${definition.required ? " *" : ""}`
    const input = (
      <FieldInput
        key={definition.key}
        id={id}
        definition={definition}
        value={values[definition.key]}
        describedBy={describedBy}
        onChange={(next) => {
          const updated = { ...values }
          if (next === undefined) delete updated[definition.key]
          else updated[definition.key] = next
          onChange(updated)
        }}
      />
    )
    return definition.type === "bool" ? (
      <Field
        key={definition.key}
        orientation="horizontal"
        className="items-start self-end"
      >
        {input}
        <div className="space-y-1">
          <FieldLabel htmlFor={id} className="font-normal">
            {label}
          </FieldLabel>
          {definition.help && (
            <FieldDescription id={describedBy}>
              {definition.help}
            </FieldDescription>
          )}
        </div>
      </Field>
    ) : (
      <Field key={definition.key}>
        <FieldLabel htmlFor={id}>{label}</FieldLabel>
        {input}
        {definition.help && (
          <FieldDescription id={describedBy}>
            {definition.help}
          </FieldDescription>
        )}
      </Field>
    )
  }
  return (
    <FieldSet>
      <FieldLegend variant="label">{legend}</FieldLegend>
      {groupFields(definitions).map(({ group, fields }) => (
        <div key={group ?? ""} className="space-y-3">
          {group && (
            <h4 className="border-b pb-1 text-sm font-medium text-muted-foreground">
              {group}
            </h4>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            {fields.map(renderField)}
          </div>
        </div>
      ))}
    </FieldSet>
  )
}
