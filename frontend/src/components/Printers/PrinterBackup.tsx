import { useMutation } from "@tanstack/react-query"
import { DatabaseBackup, Upload } from "lucide-react"
import { useState } from "react"
import { type Backup, PrintersService } from "@/client"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { ErrorNotice } from "@/components/Common/Notice"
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
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

const save = (data: unknown, name: string) => {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  )
  const link = document.createElement("a")
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

/** Backup download and restore for the printer domain (superusers). */
export function PrinterBackup({ onRestored }: { onRestored: () => void }) {
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [open, setOpen] = useState(false)
  const download = useMutation({
    mutationFn: async (credentials: boolean) =>
      (
        await PrintersService.downloadBackup({
          query: { include_credentials: credentials },
        })
      ).data,
    onSuccess: (data) => {
      save(data, `printers-${data.exported_at.slice(0, 10)}.json`)
      showSuccessToast("Backup downloaded")
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <>
      <Button
        variant="outline"
        disabled={download.isPending}
        onClick={async () => {
          const credentials = await confirm({
            title: "Include printer credentials?",
            description:
              "With credentials, the file contains printer API keys in plain text. Without them, restored printers need their keys re-entered.",
            confirmLabel: "Include credentials",
            cancelLabel: "Without credentials",
          })
          download.mutate(credentials)
        }}
      >
        <DatabaseBackup /> Backup
      </Button>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Upload /> Restore
      </Button>
      {open && (
        <RestoreDialog
          onClose={() => setOpen(false)}
          onRestored={() => {
            setOpen(false)
            onRestored()
          }}
        />
      )}
    </>
  )
}

function RestoreDialog({
  onClose,
  onRestored,
}: {
  onClose: () => void
  onRestored: () => void
}) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [backup, setBackup] = useState<Backup | null>(null)
  const [error, setError] = useState("")
  const [overwrite, setOverwrite] = useState(false)
  const restore = useMutation({
    mutationFn: () =>
      PrintersService.uploadBackup({ body: backup!, query: { overwrite } }),
    onSuccess: ({ data }) => {
      const totals = Object.values(data.tables).reduce(
        (sum, item) => ({
          created: sum.created + item.created,
          updated: sum.updated + item.updated,
          skipped: sum.skipped + item.skipped,
        }),
        { created: 0, updated: 0, skipped: 0 },
      )
      showSuccessToast(
        `Restored: ${totals.created} created, ${totals.updated} updated, ${totals.skipped} skipped`,
      )
      onRestored()
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <Dialog
      open
      onOpenChange={(value) => {
        if (!value && !restore.isPending) onClose()
      }}
    >
      <DialogContent
        className="sm:max-w-lg"
        showCloseButton={!restore.isPending}
      >
        <DialogHeader>
          <DialogTitle>Restore printer backup</DialogTitle>
          <DialogDescription>
            Missing printers, prints, log entries, filaments and print file
            records are created. Connection settings of existing printers are
            never changed. Print file contents are not part of the backup.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (backup) restore.mutate()
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="backup-file">Backup file</Label>
            <Input
              id="backup-file"
              type="file"
              accept="application/json,.json"
              onChange={async (event) => {
                setBackup(null)
                setError("")
                const file = event.target.files?.[0]
                if (!file) return
                try {
                  const data = JSON.parse(await file.text())
                  if (data?.format !== "modular-app.printers")
                    throw new Error("Not a printer backup file.")
                  setBackup(data)
                } catch (reason) {
                  setError(
                    reason instanceof SyntaxError
                      ? "The file is not valid JSON."
                      : (reason as Error).message,
                  )
                }
              }}
            />
          </div>
          {backup && (
            <p className="text-sm text-muted-foreground">
              {backup.printers?.length ?? 0} printers,{" "}
              {backup.print_jobs?.length ?? 0} prints, exported{" "}
              {new Date(backup.exported_at).toLocaleString()}
              {backup.includes_credentials ? ", with credentials" : ""}.
            </p>
          )}
          {error && <ErrorNotice>{error}</ErrorNotice>}
          <div className="flex items-center gap-2">
            <Checkbox
              id="backup-overwrite"
              checked={overwrite}
              onCheckedChange={(value) => setOverwrite(value === true)}
            />
            <Label htmlFor="backup-overwrite">
              Overwrite existing records with backup values
            </Label>
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={restore.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={restore.isPending}
              disabled={!backup}
            >
              Restore
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
