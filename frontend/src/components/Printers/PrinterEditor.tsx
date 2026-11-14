import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation } from "@tanstack/react-query"
import { AxiosError } from "axios"
import { useId, useState } from "react"
import { Controller, useForm, useWatch } from "react-hook-form"
import { type PrinterPublic, PrintersService } from "@/client"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DetailPanel } from "@/components/Common/DetailPanel"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { JsonEditor } from "@/components/Common/JsonEditor"
import { ErrorNotice } from "@/components/Common/Notice"
import { GROUPS_LIST_ID, GroupSuggestions } from "@/components/Printers/Groups"
import { MoonrakerFields } from "@/components/Printers/MoonrakerFields"
import {
  DRIVER_PROVIDERS,
  MOONRAKER_VARIANTS,
  type PrinterFormValues,
  printerSchema,
  toCreatePayload,
  toFormValues,
  toUpdatePayload,
} from "@/components/Printers/schema"
import { Button } from "@/components/ui/button"
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { formatTimestamp, handleError } from "@/utils"

const PROVIDERS = {
  moonraker: "Moonraker / Klipper",
  octoprint: "OctoPrint",
  prusalink: "PrusaLink",
}
const URLS: Record<string, [string, string]> = {
  moonraker: ["Moonraker URL", "http://printer:7125"],
  octoprint: ["OctoPrint URL", "http://octopi.local"],
  prusalink: ["PrusaLink URL", "http://printer.local"],
}

/**
 * Create (no `printer`) or edit a printer. The parent keys this by
 * id and version, so reloading the latest version resets the form.
 */
export function PrinterEditor({
  printer,
  onClose,
  onSaved,
  onReload,
}: {
  printer?: PrinterPublic
  onClose: () => void
  onSaved: () => void
  onReload: (printer: PrinterPublic) => void
}) {
  const id = useId()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const form = useForm<PrinterFormValues>({
    resolver: zodResolver(printerSchema(printer)),
    defaultValues: toFormValues(printer),
    mode: "onTouched",
  })
  const [provider, variant, replaceConnection, advanced, clearApiKey] =
    useWatch({
      control: form.control,
      name: [
        "provider",
        "provider_variant",
        "replaceConnection",
        "advanced",
        "clearApiKey",
      ],
    })
  const [serverError, setServerError] = useState("")
  const [conflict, setConflict] = useState(false)
  const [reloadOpen, setReloadOpen] = useState(false)
  const save = useMutation({
    mutationFn: async (values: PrinterFormValues) =>
      printer
        ? PrintersService.updatePrinter({
            path: { printer_id: printer.id },
            body: toUpdatePayload(values, printer),
          })
        : PrintersService.createPrinter({ body: toCreatePayload(values) }),
    gcTime: 0,
    onSuccess: () => {
      showSuccessToast(printer ? "Printer updated" : "Printer created")
      onSaved()
    },
    onError: (err) => {
      if (err instanceof AxiosError && err.response?.status === 409) {
        setConflict(true)
        setServerError(
          "This printer has changed. Your edits are preserved. Reload the latest version before saving again.",
        )
      } else handleError.call(setServerError, err)
    },
  })
  const reload = useMutation({
    mutationFn: async () =>
      (
        await PrintersService.getPrinter({
          path: { printer_id: printer!.id },
        })
      ).data,
    onSuccess: (latest) => {
      setReloadOpen(false)
      onReload(latest)
    },
    onError: handleError.bind(showErrorToast),
  })
  const busy = save.isPending || reload.isPending
  const { isDirty } = form.formState
  const { confirmDiscard } = useUnsavedChanges(
    isDirty && !save.isSuccess,
    "printer changes",
  )
  const close = async () => {
    if (!busy && (await confirmDiscard())) onClose()
  }
  /** Switching provider or variant requires new connection parameters. */
  const changeProvider = (next: string) => {
    const options = { shouldDirty: true }
    form.setValue("provider", next, options)
    form.setValue(
      "provider_variant",
      next === "moonraker" ? "default" : "",
      options,
    )
    form.setValue("replaceConnection", true, options)
    form.setValue("advanced", !DRIVER_PROVIDERS.includes(next), options)
    form.setValue("parameters", "", options)
    form.setValue("url", "", options)
    form.setValue("apiKey", "", options)
  }

  return (
    <DetailPanel
      open
      onOpenChange={(open) => {
        if (!open) void close()
      }}
      title={printer ? "Edit printer" : "New printer"}
      description="Printer details and provider connection configuration."
    >
      <form
        noValidate
        className="space-y-4"
        onSubmit={form.handleSubmit((values) => {
          setServerError("")
          save.mutate(values)
        })}
      >
        <fieldset disabled={busy}>
          <FieldGroup className="gap-4">
            <TextField form={form} name="name" label="Name" maxLength={128} />
            <TextField form={form} name="model" label="Model" maxLength={256} />
            <TextField
              form={form}
              name="group"
              label="Group"
              maxLength={128}
              list={GROUPS_LIST_ID}
              autoComplete="off"
            />
            <GroupSuggestions />
            <Field>
              <FieldLabel htmlFor={`${id}-provider`}>Provider</FieldLabel>
              <Select value={provider} onValueChange={changeProvider}>
                <SelectTrigger id={`${id}-provider`}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(PROVIDERS).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                  {!(provider in PROVIDERS) && (
                    <SelectItem value={provider}>{provider}</SelectItem>
                  )}
                </SelectContent>
              </Select>
            </Field>
            {provider === "moonraker" ? (
              <Field>
                <FieldLabel htmlFor={`${id}-variant`}>
                  Provider variant
                </FieldLabel>
                <Controller
                  control={form.control}
                  name="provider_variant"
                  render={({ field }) => (
                    <Select
                      value={field.value || "default"}
                      onValueChange={(value) => {
                        field.onChange(value)
                        form.setValue("replaceConnection", true, {
                          shouldDirty: true,
                        })
                      }}
                    >
                      <SelectTrigger id={`${id}-variant`}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {Object.entries(MOONRAKER_VARIANTS).map(
                          ([value, label]) => (
                            <SelectItem key={value} value={value}>
                              {label}
                            </SelectItem>
                          ),
                        )}
                        {field.value &&
                          !(field.value in MOONRAKER_VARIANTS) && (
                            <SelectItem value={field.value}>
                              {field.value}
                            </SelectItem>
                          )}
                      </SelectContent>
                    </Select>
                  )}
                />
                {(variant === "creality" || variant === "creality_nexusp") && (
                  <FieldDescription>
                    Uses the Moonraker WebSocket, including CFS box data when
                    available. Proprietary legacy Creality and NexusP protocols
                    are not supported.
                  </FieldDescription>
                )}
              </Field>
            ) : (
              !(provider in PROVIDERS) && (
                <TextField
                  form={form}
                  name="provider_variant"
                  label="Provider variant"
                  maxLength={128}
                />
              )
            )}
            <TextField
              form={form}
              name="toolCount"
              label="Tools"
              type="number"
              min={1}
              max={16}
              inputMode="numeric"
              description="Extruders or tool heads, e.g. 8 for a Prusa INDX. Filament and inventory spools are assigned per tool."
            />
            <TextField
              form={form}
              name="notes"
              label="Notes"
              multiline
              maxLength={10000}
            />
            {printer && (
              <CheckboxField
                form={form}
                name="replaceConnection"
                label="Edit connection settings"
                description={
                  replaceConnection
                    ? "Existing credentials are preserved. Enter a new API key to replace it, or select Remove API key."
                    : "Existing connection settings and credentials will be kept."
                }
              />
            )}
            {replaceConnection && (
              <>
                <CheckboxField
                  form={form}
                  name="advanced"
                  label="Use advanced JSON"
                />
                {advanced ? (
                  <Controller
                    control={form.control}
                    name="parameters"
                    render={({ field, fieldState }) => (
                      <JsonEditor
                        id={`${id}-parameters`}
                        label="Connection parameters (JSON)"
                        help="Enter settings to update. Omitted fields are preserved; use null to clear a value."
                        autoComplete="off"
                        validate="object"
                        error={fieldState.error?.message}
                        {...field}
                      />
                    )}
                  />
                ) : (
                  <>
                    <TextField
                      form={form}
                      name="url"
                      label={URLS[provider]?.[0] ?? "Base URL"}
                      type="url"
                      placeholder={URLS[provider]?.[1] ?? "http://printer"}
                      autoComplete="off"
                    />
                    <TextField
                      form={form}
                      name="apiKey"
                      label="API key"
                      description={
                        provider === "prusalink"
                          ? "Firmware without API keys uses digest login: enable Use advanced JSON and set url, username and password."
                          : undefined
                      }
                      type="password"
                      autoComplete="new-password"
                      // readOnly, not disabled: disabled inputs submit undefined.
                      readOnly={clearApiKey}
                      placeholder={
                        clearApiKey
                          ? "The saved key will be removed"
                          : undefined
                      }
                    />
                    {printer && (
                      <CheckboxField
                        form={form}
                        name="clearApiKey"
                        label="Remove API key"
                      />
                    )}
                    {provider === "moonraker" && (
                      <MoonrakerFields form={form} id={id} />
                    )}
                  </>
                )}
              </>
            )}
          </FieldGroup>
        </fieldset>
        {serverError && <ErrorNotice>{serverError}</ErrorNotice>}
        <div className="flex flex-wrap gap-2">
          <LoadingButton
            type="submit"
            loading={save.isPending}
            disabled={conflict || reload.isPending}
          >
            Save printer
          </LoadingButton>
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={() => void close()}
          >
            Cancel
          </Button>
          {conflict && (
            <Button
              type="button"
              variant="outline"
              onClick={() => setReloadOpen(true)}
            >
              Reload latest
            </Button>
          )}
        </div>
      </form>
      {printer && (
        <dl className="grid grid-cols-2 gap-2 border-t pt-4 text-sm">
          {(
            [
              ["ID", printer.id],
              ["Version", printer.version],
              ["Detected name", printer.detected_name],
              ["Detected model", printer.detected_model],
              ["Detected firmware", printer.detected_version],
              ["Detected at", formatTimestamp(printer.detected_at)],
              ["Created", formatTimestamp(printer.created_at)],
              ["Updated", formatTimestamp(printer.updated_at)],
            ] as const
          ).map(([label, value]) => (
            <div key={label} className="col-span-2 grid grid-cols-2 gap-2">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="break-all">{value ?? "—"}</dd>
            </div>
          ))}
        </dl>
      )}
      <ConfirmDialog
        open={reloadOpen}
        onOpenChange={setReloadOpen}
        title="Discard edits and reload?"
        description="Your unsaved edits will be replaced with the latest printer details."
        confirmLabel="Discard and reload"
        pending={reload.isPending}
        onConfirm={() => reload.mutate()}
      />
    </DetailPanel>
  )
}
