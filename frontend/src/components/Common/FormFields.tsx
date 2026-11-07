import { type ComponentProps, type ReactNode, useId } from "react"
import {
  Controller,
  type FieldValues,
  type Path,
  type UseFormReturn,
} from "react-hook-form"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"

/**
 * Label, input, help text and validation message for one react-hook-form
 * value, wired with ids, aria-invalid and aria-describedby.
 */
export function TextField<T extends FieldValues>({
  form,
  name,
  label,
  description,
  multiline = false,
  rows,
  className,
  controlClassName,
  ...input
}: {
  form: UseFormReturn<T>
  name: Path<T>
  label: string
  description?: ReactNode
  multiline?: boolean
  /** Visible lines for `multiline`. */
  rows?: number
  /** Classes for the input or textarea itself (`className` is the wrapper). */
  controlClassName?: string
} & Omit<ComponentProps<"input">, "name" | "form">) {
  const id = `${useId()}-field`
  const { error } = form.getFieldState(name, form.formState)
  const describedBy = description ? `${id}-description` : undefined
  const shared = {
    id,
    "aria-invalid": !!error,
    "aria-describedby": describedBy,
  }
  return (
    <Field data-invalid={!!error} className={className}>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      {multiline ? (
        <Textarea
          {...shared}
          className={controlClassName}
          rows={rows}
          placeholder={input.placeholder}
          spellCheck={input.spellCheck}
          maxLength={input.maxLength}
          readOnly={input.readOnly}
          {...form.register(name)}
        />
      ) : (
        <Input
          {...shared}
          className={controlClassName}
          {...input}
          {...form.register(name, { valueAsNumber: input.type === "number" })}
        />
      )}
      {description && (
        <FieldDescription id={describedBy}>{description}</FieldDescription>
      )}
      <FieldError errors={[error]} />
    </Field>
  )
}

/** Checkbox bound to a boolean form value, with optional help text. */
export function CheckboxField<T extends FieldValues>({
  form,
  name,
  label,
  description,
}: {
  form: UseFormReturn<T>
  name: Path<T>
  label: string
  description?: ReactNode
}) {
  const id = `${useId()}-checkbox`
  const { error } = form.getFieldState(name, form.formState)
  return (
    <Controller
      control={form.control}
      name={name}
      render={({ field }) => (
        <Field
          orientation="horizontal"
          data-invalid={!!error}
          className="items-start"
        >
          <Checkbox
            id={id}
            checked={field.value === true}
            onCheckedChange={(value) => field.onChange(value === true)}
            onBlur={field.onBlur}
            ref={field.ref}
            disabled={field.disabled}
            aria-describedby={description ? `${id}-description` : undefined}
          />
          <div className="space-y-1">
            <FieldLabel htmlFor={id} className="font-normal">
              {label}
            </FieldLabel>
            {description && (
              <FieldDescription id={`${id}-description`}>
                {description}
              </FieldDescription>
            )}
            <FieldError errors={[error]} />
          </div>
        </Field>
      )}
    />
  )
}
