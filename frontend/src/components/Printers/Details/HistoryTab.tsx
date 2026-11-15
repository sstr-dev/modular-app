import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Download, History, LoaderCircle, RefreshCw } from "lucide-react"
import { useState } from "react"
import { type FilamentUsage, type PrintCost, PrintersService } from "@/client"
import {
  printersListPrintJobsOptions,
  printersListPrintJobsQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { Disclosure } from "@/components/Common/Disclosure"
import { EmptyState } from "@/components/Common/EmptyState"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import {
  PrintMediaButtons,
  usePrintMedia,
} from "@/components/Printers/Camera/PrintMedia"
import { CostValue } from "@/components/Printers/Costs/format"
import {
  formatDuration,
  PRINTER_STATES,
  type Printer,
} from "@/components/Printers/Details/shared"
import { INVENTORY_LABELS } from "@/components/Printers/Inventory/SpoolInventory"
import { Button } from "@/components/ui/button"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf } from "@/lib/queryKeys"
import { getRpcClient } from "@/lib/rpc"
import { formatTimestamp, handleError } from "@/utils"

export const PAGE_SIZE = 20

/** Recorded prints and, for Moonraker, the printer's own history. */
export function HistoryTab({
  printer,
  userId,
}: {
  printer: Printer
  userId: string
}) {
  return (
    <div className="space-y-6">
      <RecordedPrints printerId={printer.id} />
      {printer.provider === "moonraker" && (
        <Disclosure bordered summary="Load history from the printer">
          <div className="pt-4">
            {userId && (
              <PrinterHistoryTab printerId={printer.id} userId={userId} />
            )}
          </div>
        </Disclosure>
      )}
    </div>
  )
}

/** Per-tool usage of a recorded print and where it was booked. */
function UsageLines({ usage }: { usage: FilamentUsage[] }) {
  const tools = usage.length > 1 || usage.some((entry) => entry.tool > 0)
  return (
    <ul className="text-xs text-muted-foreground">
      {usage.map((entry) => (
        <li key={entry.tool}>
          {[
            tools ? `T${entry.tool}` : null,
            entry.material,
            entry.used_g != null
              ? `${entry.used_g.toFixed(1)} g`
              : entry.used_mm != null
                ? `${(entry.used_mm / 1000).toFixed(2)} m`
                : null,
            entry.spool_id != null
              ? `${INVENTORY_LABELS[entry.spool_provider ?? ""] ?? entry.spool_provider} #${entry.spool_id}`
              : null,
          ]
            .filter(Boolean)
            .join(" · ")}
          {entry.error && (
            <span className="text-destructive" title={entry.error}>
              {" "}
              (not booked)
            </span>
          )}
        </li>
      ))}
    </ul>
  )
}

type JobRow = {
  id: string
  filename: string
  state: string
  started_at: string | null
  finished_at: string | null
  print_duration: number | null
  total_duration?: number | null
  filament_used_mm: number | null
  filament_usage?: FilamentUsage[]
  cost?: PrintCost | null
}
type JobHistory = {
  skip: number
  limit: number
  has_more: boolean
  data: JobRow[]
}

const jobStates: Record<string, string> = {
  ...PRINTER_STATES,
  failed: "Failed",
  interrupted: "Interrupted",
}

function JobsTable({
  jobs,
  withMedia = false,
}: {
  jobs: JobRow[]
  /** Camera snapshots and timelapses (prints recorded by this app). */
  withMedia?: boolean
}) {
  const totals = jobs.some((job) => job.total_duration !== undefined)
  const costs = jobs.some((job) => job.cost !== undefined)
  const media = usePrintMedia(withMedia ? jobs.map((job) => job.id) : [])
  const showMedia = withMedia && media.size > 0
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>File</TableHead>
          <TableHead>State</TableHead>
          <TableHead>Started / finished</TableHead>
          <TableHead>{totals ? "Print / total time" : "Print time"}</TableHead>
          <TableHead>Filament</TableHead>
          {costs && <TableHead>Cost</TableHead>}
          {showMedia && <TableHead>Camera</TableHead>}
        </TableRow>
      </TableHeader>
      <TableBody>
        {jobs.map((job) => (
          <TableRow key={job.id}>
            <TableCell className="max-w-56 whitespace-normal break-words">
              {job.filename || "—"}
            </TableCell>
            <TableCell>{jobStates[job.state] ?? "Unknown"}</TableCell>
            <TableCell>
              <div>
                {job.started_at ? formatTimestamp(job.started_at) : "—"}
              </div>
              <div className="text-xs text-muted-foreground">
                {job.finished_at ? formatTimestamp(job.finished_at) : "—"}
              </div>
            </TableCell>
            <TableCell>
              <div>{formatDuration(job.print_duration)}</div>
              {totals && (
                <div className="text-xs text-muted-foreground">
                  {formatDuration(job.total_duration)}
                </div>
              )}
            </TableCell>
            <TableCell>
              {job.filament_used_mm == null
                ? "—"
                : `${(job.filament_used_mm / 1000).toFixed(2)} m`}
              {!!job.filament_usage?.length && (
                <UsageLines usage={job.filament_usage} />
              )}
            </TableCell>
            {costs && (
              <TableCell>
                <CostValue cost={job.cost} />
              </TableCell>
            )}
            {showMedia && (
              <TableCell>
                <PrintMediaButtons media={media.get(job.id)} />
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function RecordedPrints({ printerId }: { printerId: string }) {
  const [page, setPage] = useState(0)
  const jobs = useQuery({
    ...printersListPrintJobsOptions({
      path: { printer_id: printerId },
      query: { skip: page * PAGE_SIZE, limit: PAGE_SIZE },
    }),
    refetchInterval: 30_000,
  })
  return (
    <section className="space-y-4" aria-label="Recorded prints">
      <div>
        <h3 className="font-medium">Recorded prints</h3>
        <p className="text-sm text-muted-foreground">
          Prints recorded by this application from live printer reports.
        </p>
      </div>
      <QueryState
        pending={jobs.isPending}
        error={jobs.isError}
        loadingMessage="Loading recorded prints…"
        skeleton="table"
        errorMessage="Unable to load recorded prints."
        onRetry={() => void jobs.refetch()}
      />
      {jobs.data?.count === 0 && (
        <EmptyState compact icon={History} title="No prints recorded yet." />
      )}
      {!!jobs.data?.data.length && (
        <JobsTable jobs={jobs.data.data} withMedia />
      )}
      {jobs.data && (
        <Pager
          label="Recorded print pages"
          page={page}
          onPageChange={setPage}
          count={jobs.data.count}
          pageSize={PAGE_SIZE}
          noun="prints"
          busy={jobs.isFetching}
          hideWhenSinglePage
        />
      )}
    </section>
  )
}

function PrinterHistoryTab({
  printerId,
  userId,
}: {
  printerId: string
  userId: string
}) {
  const [page, setPage] = useState(0)
  const { can } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const importHistory = useMutation({
    mutationFn: async () =>
      (
        await PrintersService.importHistory({
          path: { printer_id: printerId },
          timeout: 300_000,
        })
      ).data,
    onSuccess: (result) => {
      showSuccessToast(
        `Imported ${result.imported} prints, linked ${result.matched} recorded` +
          (result.existing ? `, ${result.existing} already imported` : "") +
          (result.truncated ? ". Older history remains; import again." : ""),
      )
      void cache.invalidateQueries({
        queryKey: allOf(printersListPrintJobsQueryKey),
      })
    },
    onError: handleError.bind(showErrorToast),
  })
  const history = useQuery({
    queryKey: ["printer-history", userId, printerId, page],
    queryFn: () =>
      getRpcClient(userId).call<JobHistory>("printers.history", {
        printer_id: printerId,
        skip: page * 20,
        limit: 20,
      }),
    retry: false,
    staleTime: 0,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
  return (
    <section
      className="space-y-4"
      aria-label="Job history"
      aria-busy={history.isFetching}
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-medium">Printer history</h3>
        <div className="flex flex-wrap gap-2">
          {can("printers:operate") && (
            <LoadingButton
              variant="outline"
              size="sm"
              loading={importHistory.isPending}
              title="Store this history as recorded prints (with costs, without booking spools)"
              onClick={() => importHistory.mutate()}
            >
              <Download />
              Import to recorded prints
            </LoadingButton>
          )}
          <Button
            variant="outline"
            size="sm"
            disabled={history.isFetching}
            onClick={() => void history.refetch()}
          >
            {history.isFetching ? (
              <LoaderCircle className="animate-spin" />
            ) : (
              <RefreshCw />
            )}
            Refresh history
          </Button>
        </div>
      </div>
      {history.isFetching && (
        <p
          role="status"
          className="flex items-center gap-2 text-sm text-muted-foreground"
        >
          <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
          Loading job history…
        </p>
      )}
      <QueryState
        pending={false}
        error={history.isError}
        loadingMessage="Loading job history…"
        skeleton="table"
        errorMessage={history.error?.message || "Unable to load job history."}
        onRetry={() => void history.refetch()}
      />
      {history.data?.data.length === 0 && (
        <EmptyState compact icon={History} title="No jobs found." />
      )}
      {!!history.data?.data.length && <JobsTable jobs={history.data.data} />}
      <Pager
        label="Print history pages"
        page={page}
        onPageChange={setPage}
        hasNext={!!history.data?.has_more}
        busy={history.isFetching}
      />
    </section>
  )
}
