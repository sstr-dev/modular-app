import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { Download, Files, FileUp, Pencil, Send, Trash2 } from "lucide-react"
import { useRef, useState } from "react"
import {
  PrintersService,
  type PrintFilePublic,
  PrintFilesService,
} from "@/client"
import { printFilesListFilesQueryKey } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { IconButton } from "@/components/Common/IconButton"
import { PageHeader } from "@/components/Common/PageHeader"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import {
  formatDuration,
  SendToPrinterDialog,
} from "@/components/Printers/SendToPrinterDialog"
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
import { Textarea } from "@/components/ui/textarea"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { formatTimestamp, handleError } from "@/utils"

export const Route = createFileRoute("/_layout/print-files")({
  staticData: { breadcrumb: "Print files" },
  component: PrintFiles,
  head: () => ({ meta: [{ title: "Print files" }] }),
})

const PAGE_SIZE = 20
const size = (bytes: number) =>
  bytes >= 1024 * 1024
    ? `${(bytes / 1024 / 1024).toFixed(1)} MB`
    : `${Math.ceil(bytes / 1024)} KB`

function PrintFiles() {
  const { can } = useAuth()
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const input = useRef<HTMLInputElement>(null)
  const [page, setPage] = useState(0)
  const [search, setSearch] = useState("")
  const [sending, setSending] = useState<PrintFilePublic | null>(null)
  const [editing, setEditing] = useState<PrintFilePublic | null>(null)
  const canOperate = can("printers:operate")
  const refresh = () =>
    cache.invalidateQueries({ queryKey: printFilesListFilesQueryKey() })
  const files = useQuery({
    queryKey: [...printFilesListFilesQueryKey(), page, search],
    queryFn: async ({ signal }) =>
      (
        await PrintFilesService.listFiles({
          query: {
            skip: page * PAGE_SIZE,
            limit: PAGE_SIZE,
            ...(search ? { search } : {}),
          },
          signal,
        })
      ).data,
    enabled: can("printers:read"),
  })
  const printers = useQuery({
    queryKey: ["print-files", "printers"],
    queryFn: async () =>
      (await PrintersService.readDashboard({ query: { limit: 100 } })).data,
    enabled: canOperate && sending !== null,
  })
  const upload = useMutation({
    mutationFn: (file: File) =>
      PrintFilesService.uploadFile({ body: { file } }),
    onSuccess: ({ data }) => {
      showSuccessToast(`${data.filename} uploaded`)
      setPage(0)
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      if (input.current) input.current.value = ""
    },
  })
  const remove = useMutation({
    mutationFn: (id: string) =>
      PrintFilesService.deleteFile({ path: { file_id: id } }),
    onSuccess: () => {
      showSuccessToast("Print file deleted")
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const download = async (file: PrintFilePublic) => {
    try {
      const { data } = await PrintFilesService.download({
        path: { file_id: file.id },
        responseType: "blob",
      })
      const url = URL.createObjectURL(data as Blob)
      const link = document.createElement("a")
      link.href = url
      link.download = file.filename
      link.click()
      URL.revokeObjectURL(url)
    } catch (error) {
      handleError.call(showErrorToast, error as Error)
    }
  }
  if (!can("printers:read"))
    return <p>You do not have permission to view print files.</p>
  return (
    <div className="space-y-6">
      <PageHeader
        title="Print files"
        description="G-code library with slicer metadata. Send files to printers through their agents."
        actions={
          canOperate && (
            <div className="flex flex-wrap gap-2">
              <input
                ref={input}
                type="file"
                accept=".gcode"
                className="hidden"
                aria-label="Choose G-code file"
                onChange={(event) => {
                  const file = event.target.files?.[0]
                  if (file) upload.mutate(file)
                }}
              />
              <LoadingButton
                loading={upload.isPending}
                onClick={() => input.current?.click()}
              >
                <FileUp /> Upload G-code
              </LoadingButton>
            </div>
          )
        }
      />
      <div className="max-w-sm space-y-2">
        <Label htmlFor="print-file-search">Search</Label>
        <Input
          id="print-file-search"
          value={search}
          placeholder="File name, printer model or material"
          onChange={(event) => {
            setSearch(event.target.value)
            setPage(0)
          }}
        />
      </div>
      <QueryState
        pending={files.isPending}
        error={files.isError}
        loadingMessage="Loading print files…"
        skeleton="table"
        errorMessage="Unable to load print files."
        onRetry={() => void files.refetch()}
      />
      {files.data?.count === 0 && (
        <EmptyState
          icon={Files}
          title={search ? "No matching files" : "No print files yet"}
          description={
            search
              ? "Try another search."
              : "Upload sliced .gcode files to send them to printers."
          }
        />
      )}
      {!!files.data?.data.length && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>File</TableHead>
              <TableHead>Printer model</TableHead>
              <TableHead>Material</TableHead>
              <TableHead>Est. time</TableHead>
              <TableHead>Filament</TableHead>
              <TableHead>Parts / plate</TableHead>
              <TableHead>Uploaded</TableHead>
              <TableHead>Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {files.data.data.map((file) => (
              <TableRow key={file.id}>
                <TableCell className="max-w-72 whitespace-normal break-words">
                  <div className="font-medium">{file.filename}</div>
                  <div className="text-xs text-muted-foreground">
                    {[file.slicer, size(file.size)].filter(Boolean).join(" · ")}
                  </div>
                </TableCell>
                <TableCell>{file.printer_model || "—"}</TableCell>
                <TableCell>{file.filament_type || "—"}</TableCell>
                <TableCell>{formatDuration(file.estimated_seconds)}</TableCell>
                <TableCell>
                  {file.filament_used_g != null
                    ? `${file.filament_used_g.toFixed(1)} g`
                    : file.filament_used_mm != null
                      ? `${(file.filament_used_mm / 1000).toFixed(2)} m`
                      : "—"}
                </TableCell>
                <TableCell>{file.parts_per_plate}</TableCell>
                <TableCell>
                  <div>{formatTimestamp(file.uploaded_at)}</div>
                  <div className="text-xs text-muted-foreground">
                    {file.uploaded_by ?? ""}
                  </div>
                </TableCell>
                <TableCell>
                  <div className="flex gap-1">
                    {canOperate && (
                      <IconButton
                        label={`Send ${file.filename} to a printer`}
                        onClick={() => setSending(file)}
                      >
                        <Send />
                      </IconButton>
                    )}
                    <IconButton
                      label={`Download ${file.filename}`}
                      onClick={() => void download(file)}
                    >
                      <Download />
                    </IconButton>
                    {canOperate && (
                      <>
                        <IconButton
                          label={`Edit ${file.filename}`}
                          onClick={() => setEditing(file)}
                        >
                          <Pencil />
                        </IconButton>
                        <IconButton
                          label={`Delete ${file.filename}`}
                          disabled={remove.isPending}
                          onClick={async () => {
                            if (
                              await confirm({
                                title: `Delete ${file.filename}?`,
                                description:
                                  "Files already on printers are not affected.",
                                confirmLabel: "Delete file",
                                destructive: true,
                              })
                            )
                              remove.mutate(file.id)
                          }}
                        >
                          <Trash2 />
                        </IconButton>
                      </>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {files.data && (
        <Pager
          page={page}
          onPageChange={setPage}
          count={files.data.count}
          pageSize={PAGE_SIZE}
          noun="files"
          busy={files.isFetching}
          hideWhenSinglePage
        />
      )}
      {sending && (
        <SendToPrinterDialog
          open
          file={sending}
          printers={printers.data?.data ?? []}
          onOpenChange={(open) => {
            if (!open) setSending(null)
          }}
        />
      )}
      {editing && (
        <EditFileDialog
          file={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            void refresh()
          }}
        />
      )}
    </div>
  )
}

function EditFileDialog({
  file,
  onClose,
  onSaved,
}: {
  file: PrintFilePublic
  onClose: () => void
  onSaved: () => void
}) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [values, setValues] = useState({
    printer_model: file.printer_model ?? "",
    filament_type: file.filament_type ?? "",
    parts_per_plate: String(file.parts_per_plate),
    notes: file.notes,
  })
  const save = useMutation({
    mutationFn: () =>
      PrintFilesService.updateFile({
        path: { file_id: file.id },
        body: {
          printer_model: values.printer_model,
          filament_type: values.filament_type,
          parts_per_plate: Math.max(1, Number(values.parts_per_plate) || 1),
          notes: values.notes,
        },
      }),
    onSuccess: () => {
      showSuccessToast("Print file updated")
      onSaved()
    },
    onError: handleError.bind(showErrorToast),
  })
  const field = (name: keyof typeof values) => ({
    id: `print-file-${name}`,
    value: values[name],
    onChange: (
      event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>,
    ) => setValues({ ...values, [name]: event.target.value }),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !save.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-lg" showCloseButton={!save.isPending}>
        <DialogHeader>
          <DialogTitle>Edit {file.filename}</DialogTitle>
          <DialogDescription>
            Correct metadata the slicer did not provide.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            save.mutate()
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="print-file-printer_model">Printer model</Label>
              <Input maxLength={128} {...field("printer_model")} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="print-file-filament_type">Material</Label>
              <Input maxLength={64} {...field("filament_type")} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="print-file-parts_per_plate">
                Parts per plate
              </Label>
              <Input
                type="number"
                min={1}
                max={10000}
                {...field("parts_per_plate")}
              />
            </div>
          </div>
          <div className="space-y-2">
            <Label htmlFor="print-file-notes">Notes</Label>
            <Textarea maxLength={10000} {...field("notes")} />
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={save.isPending}>
              Save
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
