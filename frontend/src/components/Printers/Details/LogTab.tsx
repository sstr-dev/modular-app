import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { NotebookPen } from "lucide-react"
import { useState } from "react"
import { PrintersService } from "@/client"
import {
  printersListLogOptions,
  printersListLogQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { PAGE_SIZE } from "@/components/Printers/Details/HistoryTab"
import { Badge } from "@/components/ui/badge"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { Textarea } from "@/components/ui/textarea"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf } from "@/lib/queryKeys"
import { formatTimestamp, handleError } from "@/utils"

const logKinds: Record<string, string> = {
  note: "Note",
  hold: "Held",
  release: "Released",
  decommission: "Decommissioned",
  recommission: "Recommissioned",
  command: "Command",
  material: "Filament",
  spoolman: "Spoolman",
  spool: "Spool",
  production: "Production",
  power_off: "Power off",
  maintenance: "Maintenance",
}

/** Operator notes and actions, newest first. */
export function PrinterLog({ printerId }: { printerId: string }) {
  const { can } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const [note, setNote] = useState("")
  const log = useQuery(
    printersListLogOptions({
      path: { printer_id: printerId },
      query: { skip: page * PAGE_SIZE, limit: PAGE_SIZE },
    }),
  )
  const add = useMutation({
    mutationFn: () =>
      PrintersService.addNote({
        path: { printer_id: printerId },
        body: { note: note.trim() },
      }),
    onSuccess: () => {
      setNote("")
      setPage(0)
      showSuccessToast("Note added")
      void cache.invalidateQueries({
        queryKey: allOf(printersListLogQueryKey),
      })
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <section className="space-y-4" aria-label="Printer log">
      {can("printers:operate") && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (note.trim()) add.mutate()
          }}
        >
          <Label htmlFor="printer-log-note">Add note</Label>
          <Textarea
            id="printer-log-note"
            value={note}
            maxLength={10000}
            placeholder="e.g. Nozzle replaced, belts tensioned"
            onChange={(event) => setNote(event.target.value)}
          />
          <LoadingButton
            type="submit"
            size="sm"
            loading={add.isPending}
            disabled={!note.trim()}
          >
            Add note
          </LoadingButton>
        </form>
      )}
      <QueryState
        pending={log.isPending}
        error={log.isError}
        loadingMessage="Loading log…"
        skeleton="table"
        errorMessage="Unable to load the printer log."
        onRetry={() => void log.refetch()}
      />
      {log.data?.count === 0 && (
        <EmptyState
          compact
          icon={NotebookPen}
          title="No log entries yet."
          description="Notes, holds, decommissioning and print commands appear here."
        />
      )}
      {!!log.data?.data.length && (
        <ol className="divide-y rounded-md border">
          {log.data.data.map((entry) => (
            <li key={entry.id} className="space-y-1 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline">
                  {logKinds[entry.kind] ?? entry.kind}
                </Badge>
                <span className="text-xs text-muted-foreground">
                  {formatTimestamp(entry.created_at)}
                  {entry.actor ? ` · ${entry.actor}` : ""}
                </span>
              </div>
              {entry.note && (
                <p className="whitespace-pre-wrap break-words">{entry.note}</p>
              )}
            </li>
          ))}
        </ol>
      )}
      {log.data && (
        <Pager
          label="Printer log pages"
          page={page}
          onPageChange={setPage}
          count={log.data.count}
          pageSize={PAGE_SIZE}
          noun="entries"
          busy={log.isFetching}
          hideWhenSinglePage
        />
      )}
    </section>
  )
}
