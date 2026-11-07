import { Plus, Trash2 } from "lucide-react"
import { Controller, type UseFormReturn, useFieldArray } from "react-hook-form"
import type { OIDCRole } from "@/client"
import { TextField } from "@/components/Common/FormFields"
import { IconButton } from "@/components/Common/IconButton"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { FieldError } from "@/components/ui/field"
import { Label } from "@/components/ui/label"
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
              <fieldset
                className="space-y-2"
                aria-label={`Roles for group ${index + 1}`}
              >
                <div className="flex flex-wrap gap-4">
                  {roles.map((role) => {
                    const id = `${row.id}-${role.key}`
                    return (
                      <div key={role.key} className="flex items-center gap-2">
                        <Checkbox
                          id={id}
                          checked={field.value.includes(role.key)}
                          onCheckedChange={(checked) =>
                            field.onChange(
                              checked === true
                                ? [...field.value, role.key]
                                : field.value.filter((key) => key !== role.key),
                            )
                          }
                        />
                        <Label htmlFor={id}>{role.name}</Label>
                      </div>
                    )
                  })}
                </div>
                <FieldError errors={[fieldState.error]} />
              </fieldset>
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
