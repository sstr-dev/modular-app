import { useMutation, useQueryClient } from "@tanstack/react-query"
import { FileSpreadsheet } from "lucide-react"
import { useState } from "react"
import { type ImportResult, PrintersService } from "@/client"
import { printersListGroupsQueryKey } from "@/client/@tanstack/react-query.gen"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

const statusText: Record<string, string> = {
  ready: "Will be created",
  created: "Created",
  exists: "Already exists",
  invalid: "Invalid",
}
const statusVariant = {
  ready: "info",
  created: "success",
  exists: "secondary",
  invalid: "danger",
} as const

/** CSV import for superusers: preview (dry run), then create. */
export function PrinterImport({ onImported }: { onImported: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <FileSpreadsheet /> Import CSV
      </Button>
      {open && (
        <ImportDialog
          onClose={() => setOpen(false)}
          onImported={() => {
            setOpen(false)
            onImported()
          }}
        />
      )}
    </>
  )
}

function ImportDialog({
  onClose,
  onImported,
}: {
  onClose: () => void
  onImported: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportResult | null>(null)
  const run = useMutation({
    mutationFn: async (dryRun: boolean) =>
      (
        await PrintersService.importPrinters({
          body: { file: file! },
          query: { dry_run: dryRun },
        })
      ).data,
    onSuccess: (result) => {
      if (result.dry_run) {
        setPreview(result)
        return
      }
      showSuccessToast(`${result.created} printers imported`)
      void cache.invalidateQueries({ queryKey: printersListGroupsQueryKey() })
      onImported()
    },
    onError: handleError.bind(showErrorToast),
  })
  const ready =
    preview?.rows.filter((row) => row.status === "ready").length ?? 0
  return (
    <Dialog
      open
      onOpenChange={(value) => {
        if (!value && !run.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-2xl" showCloseButton={!run.isPending}>
        <DialogHeader>
          <DialogTitle>Import printers from CSV</DialogTitle>
          <DialogDescription>
            Header row with <code>name</code> (required) and optionally{" "}
            <code>provider</code> (moonraker, octoprint, prusalink),{" "}
            <code>url</code> or <code>ip</code>, <code>api_key</code>,{" "}
            <code>group</code>, <code>model</code>, <code>notes</code>.
            Separated by comma, semicolon or tab. Existing names are skipped.
            Agents are assigned afterwards under Agents.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <Label htmlFor="printer-import-file">CSV file</Label>
          <Input
            id="printer-import-file"
            type="file"
            accept=".csv,text/csv,text/plain"
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null)
              setPreview(null)
            }}
          />
        </div>
        {preview && (
          <div className="max-h-80 overflow-y-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Row</TableHead>
                  <TableHead>Name</TableHead>
                  <TableHead>Result</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {preview.rows.map((row) => (
                  <TableRow key={row.row}>
                    <TableCell>{row.row}</TableCell>
                    <TableCell>{row.name ?? "—"}</TableCell>
                    <TableCell className="whitespace-normal">
                      <StatusBadge
                        status={statusText[row.status] ?? row.status}
                        variant={
                          statusVariant[
                            row.status as keyof typeof statusVariant
                          ]
                        }
                      />
                      {row.error && (
                        <span className="ml-2 text-xs text-muted-foreground">
                          {row.error}
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            disabled={run.isPending}
            onClick={onClose}
          >
            Cancel
          </Button>
          {preview ? (
            <LoadingButton
              loading={run.isPending}
              disabled={!ready}
              onClick={() => run.mutate(false)}
            >
              Import {ready} printers
            </LoadingButton>
          ) : (
            <LoadingButton
              loading={run.isPending}
              disabled={!file}
              onClick={() => run.mutate(true)}
            >
              Check file
            </LoadingButton>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
