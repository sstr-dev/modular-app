import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Send } from "lucide-react"
import { useState } from "react"
import { PrintersService, type PrintFilePublic } from "@/client"
import {
  printersListLogQueryKey,
  printFilesListFilesOptions,
} from "@/client/@tanstack/react-query.gen"
import { WarningNotice } from "@/components/Common/Notice"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import type { Printer } from "@/components/Printers/Details/shared"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

export const formatDuration = (seconds: number | null | undefined) =>
  seconds == null
    ? "—"
    : `${Math.floor(seconds / 3600)}h ${Math.floor(seconds / 60) % 60}m`

const normalized = (value?: string | null) =>
  (value ?? "").toLowerCase().replace(/[^a-z0-9]/g, "")

/** Mismatches between file metadata and printer; informational only. */
export function compatibilityWarnings(
  file: PrintFilePublic,
  printer: Printer,
): string[] {
  const warnings = []
  const model = printer.model || printer.detected_model
  if (
    file.printer_model &&
    model &&
    !normalized(file.printer_model).includes(normalized(model)) &&
    !normalized(model).includes(normalized(file.printer_model))
  )
    warnings.push(
      `Sliced for ${file.printer_model}, but the printer is a ${model}.`,
    )
  if (
    file.filament_type &&
    printer.loaded_material &&
    normalized(file.filament_type) !== normalized(printer.loaded_material)
  )
    warnings.push(
      `Sliced for ${file.filament_type}, but ${printer.loaded_material} is loaded.`,
    )
  if (["printing", "paused"].includes(printer.state))
    warnings.push("The printer is busy; it will reject a new print.")
  if (printer.is_held) warnings.push("The printer is held.")
  return warnings
}

/**
 * Upload a print file to a printer and optionally start it. Pass `printer` to
 * choose a file, or `file` plus the candidate `printers` to choose a printer.
 */
export function SendToPrinterDialog({
  open,
  onOpenChange,
  printer: fixedPrinter,
  file: fixedFile,
  printers = [],
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  printer?: Printer
  file?: PrintFilePublic
  printers?: Printer[]
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [printerId, setPrinterId] = useState(fixedPrinter?.id ?? "")
  const [fileId, setFileId] = useState(fixedFile?.id ?? "")
  const [start, setStart] = useState(true)
  const files = useQuery({
    ...printFilesListFilesOptions({ query: { limit: 100 } }),
    enabled: open && !fixedFile,
  })
  const printer = fixedPrinter ?? printers.find((item) => item.id === printerId)
  const file = fixedFile ?? files.data?.data.find((item) => item.id === fileId)
  const send = useMutation({
    mutationFn: () =>
      PrintersService.sendFile({
        path: { printer_id: printer!.id },
        body: { file_id: file!.id, start },
      }),
    onSuccess: () => {
      showSuccessToast(start ? "Print started" : "File uploaded to printer")
      onOpenChange(false)
      void invalidate(cache, [
        ["printer-dashboard"],
        allOf(printersListLogQueryKey),
      ])
    },
    onError: handleError.bind(showErrorToast),
  })
  const warnings = printer && file ? compatibilityWarnings(file, printer) : []
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        if (!send.isPending) onOpenChange(value)
      }}
    >
      <DialogContent className="sm:max-w-lg" showCloseButton={!send.isPending}>
        <DialogHeader>
          <DialogTitle>
            {fixedPrinter
              ? `Print on ${fixedPrinter.name}`
              : `Send ${fixedFile?.filename ?? "file"}`}
          </DialogTitle>
          <DialogDescription>
            The printer's agent downloads the file and uploads it to the
            printer. Large files can take a few minutes.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (printer && file) send.mutate()
          }}
        >
          {!fixedPrinter && (
            <div className="space-y-2">
              <Label htmlFor="send-printer">Printer</Label>
              <SearchableSelect
                id="send-printer"
                value={printerId}
                onValueChange={setPrinterId}
                options={printers.map((item) => ({
                  value: item.id,
                  label: item.name,
                  description:
                    [item.model, item.group].filter(Boolean).join(" · ") ||
                    undefined,
                }))}
                placeholder="Choose a printer…"
                searchPlaceholder="Search printers by name, model, group…"
                emptyMessage="No matching printer."
              />
            </div>
          )}
          {!fixedFile && (
            <div className="space-y-2">
              <Label htmlFor="send-file">Print file</Label>
              <SearchableSelect
                id="send-file"
                value={fileId}
                disabled={files.isPending || files.data?.count === 0}
                onValueChange={setFileId}
                options={(files.data?.data ?? []).map((item) => ({
                  value: item.id,
                  label: item.filename,
                  description:
                    [
                      item.printer_model,
                      item.filament_type,
                      item.estimated_seconds
                        ? formatDuration(item.estimated_seconds)
                        : null,
                    ]
                      .filter(Boolean)
                      .join(" · ") || undefined,
                }))}
                placeholder={
                  files.data?.count === 0
                    ? "No print files uploaded"
                    : "Choose a file…"
                }
                searchPlaceholder="Search files by name, model, material…"
                emptyMessage="No matching file."
              />
            </div>
          )}
          <div className="flex items-center gap-2">
            <Checkbox
              id="send-start"
              checked={start}
              onCheckedChange={(value) => setStart(value === true)}
            />
            <Label htmlFor="send-start">Start printing immediately</Label>
          </div>
          {warnings.length > 0 && (
            <WarningNotice title="Check before printing">
              <ul className="list-disc pl-4">
                {warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            </WarningNotice>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={send.isPending}
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={send.isPending}
              disabled={!printer || !file}
            >
              <Send />
              {start ? "Send and print" : "Send"}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
