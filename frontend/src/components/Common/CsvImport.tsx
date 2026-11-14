import { useMutation } from "@tanstack/react-query"
import { FileSpreadsheet } from "lucide-react"
import { type ReactNode, useState } from "react"
import type { ImportResult } from "@/client"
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

type CsvImportProps = {
  /** Dialog title, e.g. "Import printers from CSV". */
  title: string
  /** Expected columns and rules. */
  description: ReactNode
  /** Plural noun for the result, e.g. "printers". */
  noun: string
  /** Upload the file; dry runs only validate. */
  upload: (file: File, dryRun: boolean) => Promise<ImportResult>
  onImported: () => void
}

/** CSV import button and dialog: check the file (dry run), then import. */
export function CsvImport(props: CsvImportProps) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <FileSpreadsheet /> Import CSV
      </Button>
      {open && (
        <CsvImportDialog
          {...props}
          onClose={() => setOpen(false)}
          onImported={() => {
            setOpen(false)
            props.onImported()
          }}
        />
      )}
    </>
  )
}

function CsvImportDialog({
  title,
  description,
  noun,
  upload,
  onClose,
  onImported,
}: CsvImportProps & { onClose: () => void }) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportResult | null>(null)
  const run = useMutation({
    mutationFn: (dryRun: boolean) => upload(file!, dryRun),
    onSuccess: (result) => {
      if (result.dry_run) {
        setPreview(result)
        return
      }
      showSuccessToast(`${result.created} ${noun} imported`)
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
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <Label htmlFor="csv-import-file">CSV file</Label>
          <Input
            id="csv-import-file"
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
              Import {ready} {noun}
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
