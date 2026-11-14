import { useMutation, useQueryClient } from "@tanstack/react-query"
import { CheckCircle2, Lock, PlugZap, XCircle } from "lucide-react"
import { useState } from "react"
import {
  type JsonValue,
  type SectionTestResult,
  type SectionUpdate,
  type SettingField,
  type SettingsSection,
  SettingsService,
} from "@/client"
import { settingsListSectionsQueryKey } from "@/client/@tanstack/react-query.gen"
import { Disclosure } from "@/components/Common/Disclosure"
import { MultiSearchableSelect } from "@/components/Common/MultiSearchableSelect"
import { ErrorNotice } from "@/components/Common/Notice"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { PasswordInput } from "@/components/ui/password-input"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { getErrorMessage } from "@/utils"

type Secret = { value: string; clear: boolean }

const locked = (field: SettingField) => field.source === "env"

/** Fields by category in first-appearance order; null is an unnamed block. */
function groupFields(fields: SettingField[]) {
  const groups = new Map<string | null, SettingField[]>()
  for (const field of fields) {
    const key = field.group ?? null
    groups.set(key, [...(groups.get(key) ?? []), field])
  }
  return [...groups.entries()]
}

function initialValues(section: SettingsSection): Record<string, string> {
  return Object.fromEntries(
    section.fields
      .filter((field) => field.kind !== "secret")
      .map((field) => [
        field.name,
        field.value === null || field.value === undefined
          ? ""
          : Array.isArray(field.value)
            ? field.value.join(",")
            : String(field.value),
      ]),
  )
}

function payload(
  section: SettingsSection,
  values: Record<string, string>,
  secrets: Record<string, Secret>,
): SectionUpdate {
  const result: Record<string, JsonValue> = {}
  const secretValues: Record<string, string | null> = {}
  for (const field of section.fields) {
    if (locked(field)) continue
    if (field.kind === "secret") {
      const secret = secrets[field.name]
      if (secret?.clear) secretValues[field.name] = null
      else if (secret?.value) secretValues[field.name] = secret.value
      continue
    }
    const raw = values[field.name]?.trim() ?? ""
    if (field.kind === "multiselect")
      result[field.name] = raw ? raw.split(",") : []
    else if (field.kind === "boolean") result[field.name] = raw === "true"
    else if (raw === "") {
      // Empty uses the default; nullable fields are cleared explicitly.
      if (field.nullable) result[field.name] = null
    } else if (field.kind === "number" || field.kind === "integer")
      result[field.name] = Number(raw)
    else result[field.name] = raw
  }
  return { values: result, secrets: secretValues }
}

/** Up to this many options are shown as checkboxes, more as a dropdown. */
const CHECKBOX_LIMIT = 6

export function ModuleSettingsForm({ section }: { section: SettingsSection }) {
  const cache = useQueryClient()
  const { showSuccessToast } = useCustomToast()
  const [values, setValues] = useState(() => initialValues(section))
  const [secrets, setSecrets] = useState<Record<string, Secret>>({})
  const [dirty, setDirty] = useState(false)
  const [result, setResult] = useState<SectionTestResult | null>(null)
  useUnsavedChanges(dirty, `${section.label} settings`)

  const save = useMutation({
    mutationFn: async () =>
      (
        await SettingsService.updateSection({
          path: { key: section.key },
          body: payload(section, values, secrets),
          timeout: 10000,
        })
      ).data,
    onSuccess: (data) => {
      setDirty(false)
      setResult(null)
      cache.setQueryData(
        settingsListSectionsQueryKey(),
        (previous: SettingsSection[] | undefined) =>
          previous?.map((item) => (item.key === data.key ? data : item)),
      )
      showSuccessToast(`${section.label} settings saved`)
    },
  })
  const test = useMutation({
    mutationFn: async () =>
      (
        await SettingsService.testSection({
          path: { key: section.key },
          timeout: 30000,
        })
      ).data,
    onSuccess: setResult,
  })

  function change(name: string, value: string) {
    setValues((previous) => ({ ...previous, [name]: value }))
    setDirty(true)
  }
  function changeSecret(name: string, secret: Secret) {
    setSecrets((previous) => ({ ...previous, [name]: secret }))
    setDirty(true)
  }

  return (
    <form
      className="max-w-xl space-y-4"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate()
      }}
    >
      <p className="text-sm text-muted-foreground">{section.description}</p>
      <fieldset disabled={save.isPending} className="space-y-4">
        {groupFields(section.fields).map(([group, fields], index) => {
          const inputs = fields.map((field) => (
            <FieldInput
              key={field.name}
              field={field}
              value={values[field.name] ?? ""}
              secret={secrets[field.name]}
              encryption={section.encryption_available}
              onChange={(value) => change(field.name, value)}
              onSecret={(secret) => changeSecret(field.name, secret)}
            />
          ))
          if (!group)
            return (
              <div key="" className="space-y-4">
                {inputs}
              </div>
            )
          const configured = fields.some((field) => field.source !== "default")
          return (
            <Disclosure
              key={group}
              bordered
              defaultOpen={index === 0 || configured}
              summary={
                <span className="flex flex-1 items-center justify-between gap-2">
                  <span className="font-medium">{group}</span>
                  <span className="text-xs font-normal text-muted-foreground">
                    {configured ? "Configured" : "Not set"}
                  </span>
                </span>
              }
            >
              <div className="space-y-4 px-3 pb-3">{inputs}</div>
            </Disclosure>
          )
        })}
        {section.fields.some(locked) && (
          <p className="text-sm text-muted-foreground">
            Locked fields are set by environment variables, which take
            precedence over saved values.
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" disabled={!dirty}>
            Save
          </Button>
          {section.testable && (
            <Button
              type="button"
              variant="outline"
              disabled={dirty || test.isPending}
              title={dirty ? "Save first; the test uses saved settings" : ""}
              onClick={() => test.mutate()}
            >
              <PlugZap />
              {test.isPending ? "Testing…" : "Test"}
            </Button>
          )}
          {section.updated_at && (
            <span className="text-xs text-muted-foreground">
              Saved {new Date(section.updated_at).toLocaleString()}
              {section.updated_by ? ` by ${section.updated_by}` : ""}
            </span>
          )}
        </div>
      </fieldset>
      {result && (
        <p
          className={`flex items-center gap-2 text-sm ${result.ok ? "text-green-600 dark:text-green-500" : "text-destructive"}`}
        >
          {result.ok ? (
            <CheckCircle2 className="size-4" />
          ) : (
            <XCircle className="size-4" />
          )}
          {result.message}
        </p>
      )}
      {save.isError && <ErrorNotice>{getErrorMessage(save.error)}</ErrorNotice>}
      {test.isError && <ErrorNotice>{getErrorMessage(test.error)}</ErrorNotice>}
    </form>
  )
}

function FieldInput({
  field,
  value,
  secret,
  encryption,
  onChange,
  onSecret,
}: {
  field: SettingField
  value: string
  secret: Secret | undefined
  encryption: boolean
  onChange: (value: string) => void
  onSecret: (secret: Secret) => void
}) {
  const id = `module-setting-${field.name}`
  const isLocked = locked(field)
  const label = (
    <div className="flex items-center gap-2">
      <Label htmlFor={id}>{field.label}</Label>
      {isLocked && (
        <Badge variant="secondary" className="gap-1 font-normal">
          <Lock className="size-3" />
          {field.env_name}
        </Badge>
      )}
    </div>
  )
  const help = field.description && (
    <p className="text-xs text-muted-foreground">{field.description}</p>
  )

  if (field.kind === "boolean")
    return (
      <div className="space-y-1">
        <div className="flex items-center gap-2">
          <Checkbox
            id={id}
            disabled={isLocked}
            checked={value === "true"}
            onCheckedChange={(checked) => onChange(String(checked === true))}
          />
          {label}
        </div>
        {help}
      </div>
    )

  if (field.kind === "secret") {
    const cleared = secret?.clear ?? false
    const unavailable = !isLocked && !encryption
    return (
      <div className="space-y-2">
        {label}
        <div className="flex gap-2">
          <div className="flex-1">
            <PasswordInput
              id={id}
              autoComplete="new-password"
              disabled={isLocked || unavailable}
              placeholder={
                isLocked || (field.is_set && !cleared)
                  ? "•••••••• (stored, enter to replace)"
                  : "Not set"
              }
              value={secret?.value ?? ""}
              onChange={(event) =>
                onSecret({ value: event.target.value, clear: false })
              }
            />
          </div>
          {field.is_set && !isLocked && (
            <Button
              type="button"
              variant="outline"
              onClick={() => onSecret({ value: "", clear: !cleared })}
            >
              {cleared ? "Keep" : "Remove"}
            </Button>
          )}
        </div>
        {unavailable && (
          <p className="text-xs text-muted-foreground">
            Configure DB_ENC_KEY to store secrets in the database, or set{" "}
            {field.env_name} in the environment.
          </p>
        )}
        {cleared && (
          <p className="text-xs text-muted-foreground">
            The stored value is removed when you save.
          </p>
        )}
        {help}
      </div>
    )
  }

  // Long option lists get a searchable dropdown instead of checkboxes.
  if (
    field.kind === "multiselect" &&
    (field.options?.length ?? 0) > CHECKBOX_LIMIT
  )
    return (
      <div className="space-y-2">
        {label}
        <MultiSearchableSelect
          id={id}
          disabled={isLocked}
          values={value ? value.split(",") : []}
          onValuesChange={(next) => onChange(next.join(","))}
          options={field.options ?? []}
        />
        {help}
      </div>
    )

  // Comma-separated text with values to pick from (e.g. Home Assistant).
  if (field.kind === "text" && field.suggestions)
    return (
      <div className="space-y-2">
        {label}
        <MultiSearchableSelect
          id={id}
          disabled={isLocked}
          allowCustom
          values={splitList(value)}
          onValuesChange={(next) => onChange(next.join(", "))}
          options={field.suggestions}
          placeholder="Select or type a name…"
          searchPlaceholder="Search or add…"
        />
        {help}
      </div>
    )

  if (field.kind === "multiselect") {
    const selected = new Set(value ? value.split(",") : [])
    return (
      <fieldset className="space-y-2">
        <legend className="mb-2">{label}</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {field.options?.map((option) => (
            <div key={option.value} className="flex items-center gap-2">
              <Checkbox
                id={`${id}-${option.value}`}
                disabled={isLocked}
                checked={selected.has(option.value)}
                onCheckedChange={(checked) => {
                  const next = new Set(selected)
                  if (checked === true) next.add(option.value)
                  else next.delete(option.value)
                  // Keep the option order.
                  onChange(
                    (field.options ?? [])
                      .map((item) => item.value)
                      .filter((item) => next.has(item))
                      .join(","),
                  )
                }}
              />
              <Label htmlFor={`${id}-${option.value}`} className="font-normal">
                {option.label}
              </Label>
            </div>
          ))}
        </div>
        {help}
      </fieldset>
    )
  }

  if (field.kind === "select")
    return (
      <div className="space-y-2">
        {label}
        <NativeSelect
          id={id}
          disabled={isLocked}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        >
          {field.nullable && <option value="">Automatic</option>}
          {field.options?.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </NativeSelect>
        {help}
      </div>
    )

  const numeric = field.kind === "number" || field.kind === "integer"
  return (
    <div className="space-y-2">
      {label}
      <Input
        id={id}
        disabled={isLocked}
        type={numeric ? "number" : field.kind === "text" ? "text" : field.kind}
        inputMode={numeric ? "decimal" : undefined}
        step={field.kind === "integer" ? 1 : numeric ? "any" : undefined}
        min={field.minimum ?? undefined}
        max={field.maximum ?? undefined}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      {help}
    </div>
  )
}

const splitList = (value: string) =>
  value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean)
