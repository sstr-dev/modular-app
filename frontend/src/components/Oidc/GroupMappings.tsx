import { Plus, Trash2 } from "lucide-react"
import { Controller, type UseFormReturn, useFieldArray } from "react-hook-form"
import type { OIDCRole } from "@/client"
import { TextField } from "@/components/Common/FormFields"
import { IconButton } from "@/components/Common/IconButton"
import { MultiSearchableSelect } from "@/components/Common/MultiSearchableSelect"
import { Button } from "@/components/ui/button"

import { FieldError } from "@/components/ui/field"
import type { OidcFormValues } from "./schema"

/** External groups and the local roles each one grants. */
export function GroupMappings({
  form,
  roles,
}: {
  form: UseFormReturn<OidcFormValues>
  roles: OIDCRole[]
}) {
  const rows = useFieldArray({ control: form.control, name: "groups" })
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-medium">Group mappings</h3>
      {rows.fields.length === 0 && (
        <p className="text-sm text-muted-foreground">
          No group mappings configured.
        </p>
      )}
      {rows.fields.map((row, index) => (
        <div key={row.id} className="space-y-3 rounded-md border p-3">
          <div className="flex items-start gap-2">
            <TextField
              form={form}
              name={`groups.${index}.group`}
              label={`External group ${index + 1}`}
              className="flex-1"
            />
            <IconButton
              type="button"
              variant="outline"
              className="mt-6"
              label={`Remove group ${index + 1}`}
              onClick={() => rows.remove(index)}
            >
              <Trash2 aria-hidden="true" />
            </IconButton>
          </div>
          <Controller
            control={form.control}
            name={`groups.${index}.roles`}
            render={({ field, fieldState }) => (
              <div className="space-y-2">
                <MultiSearchableSelect
                  aria-label={`Roles for group ${index + 1}`}
                  aria-invalid={!!fieldState.error}
                  values={field.value}
                  onValuesChange={field.onChange}
                  placeholder="Select roles…"
                  searchPlaceholder="Search roles…"
                  options={roles.map((role) => ({
                    value: role.key,
                    label: role.name,
                  }))}
                />
                <FieldError errors={[fieldState.error]} />
              </div>
            )}
          />
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        onClick={() => rows.append({ group: "", roles: [] })}
      >
        <Plus aria-hidden="true" />
        Add group mapping
      </Button>
    </div>
  )
}
