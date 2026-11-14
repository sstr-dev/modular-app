import { Controller, type UseFormReturn } from "react-hook-form"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { JsonEditor } from "@/components/Common/JsonEditor"
import type { PrinterFormValues } from "@/components/Printers/schema"

/** WebSocket capture and event-logging settings of a Moonraker connection. */
export function MoonrakerFields({
  form,
  id,
}: {
  form: UseFormReturn<PrinterFormValues>
  id: string
}) {
  return (
    <div className="space-y-3 rounded-md border p-3">
      <h3 className="font-medium">WebSocket and event logging</h3>
      <CheckboxField form={form} name="wsEnabled" label="Enable WebSocket" />
      <TextField
        form={form}
        name="wsUrl"
        label="WebSocket URL (optional)"
        type="url"
        placeholder="Derived from Moonraker URL"
      />
      <TextField
        form={form}
        name="captureEvents"
        label="Capture events"
        multiline
        spellCheck={false}
        description="Exact names separated by commas. * captures all; blank forwards no notifications. Connection health is always reported."
      />
      <Controller
        control={form.control}
        name="objects"
        render={({ field, fieldState }) => (
          <JsonEditor
            id={`${id}-objects`}
            label="Object subscriptions (JSON, optional)"
            help="Blank uses printer defaults. Map object names to null for all fields or to field lists; an empty object subscribes to none."
            className="min-h-24"
            validate="object"
            error={fieldState.error?.message}
            {...field}
          />
        )}
      />
      <CheckboxField form={form} name="logSend" label="Log sent messages" />
      <CheckboxField
        form={form}
        name="logReceive"
        label="Log received messages"
      />
      <TextField
        form={form}
        name="logEvents"
        label="Log events / methods"
        description="Independent of capture: * logs all selected directions; blank logs none. Response logs use their request method."
      />
      <CheckboxField
        form={form}
        name="logPayload"
        label="Log payloads (redacted)"
      />
    </div>
  )
}
