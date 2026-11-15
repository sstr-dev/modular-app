import { useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { History } from "lucide-react"
import { useState } from "react"
import { PrintersService } from "@/client"
import { CsvExportButton } from "@/components/Common/CsvExportButton"
import { CsvImport } from "@/components/Common/CsvImport"
import { EmptyState } from "@/components/Common/EmptyState"
import { PageHeader } from "@/components/Common/PageHeader"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import {
  PrintMediaButtons,
  usePrintMedia,
} from "@/components/Printers/Camera/PrintMedia"
import { CostValue, formatMoney } from "@/components/Printers/Costs/format"
import { GroupSelect } from "@/components/Printers/Groups"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import useAuth from "@/hooks/useAuth"
import { formatTimestamp } from "@/utils"

export const Route = createFileRoute("/_layout/print-jobs")({
  staticData: { breadcrumb: "Print history" },
  component: PrintJobs,
  head: () => ({ meta: [{ title: "Print history" }] }),
})

const PAGE_SIZE = 50
const STATES = {
  printing: "Printing",
  paused: "Paused",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
} as const
type State = keyof typeof STATES

const duration = (seconds: number | null | undefined) =>
  seconds == null
    ? "—"
    : `${Math.floor(seconds / 3600)}h ${Math.floor(seconds / 60) % 60}m`

/** Local date as yyyy-mm-dd. */
const isoDay = (date: Date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`

/** Date ranges (inclusive, local days) for the period select. */
function periods(today = new Date()): [string, string, string, string][] {
  const y = today.getFullYear()
  const m = today.getMonth()
  const d = today.getDate()
  const day = (year: number, month: number, date: number) =>
    isoDay(new Date(year, month, date))
  return [
    ["today", "Today", day(y, m, d), day(y, m, d)],
    ["7d", "Last 7 days", day(y, m, d - 6), day(y, m, d)],
    ["30d", "Last 30 days", day(y, m, d - 29), day(y, m, d)],
    ["month", "This month", day(y, m, 1), day(y, m + 1, 0)],
    ["last-month", "Last month", day(y, m - 1, 1), day(y, m, 0)],
    [
      "quarter",
      "This quarter",
      day(y, m - (m % 3), 1),
      day(y, m - (m % 3) + 3, 0),
    ],
    ["year", "This year", day(y, 0, 1), day(y, 11, 31)],
    ["last-year", "Last year", day(y - 1, 0, 1), day(y - 1, 11, 31)],
  ]
}

/** Local date (yyyy-mm-dd) as the start of that day in ISO, optionally +1 day. */
const dayStart = (value: string, nextDay = false) => {
  if (!value) return undefined
  const date = new Date(`${value}T00:00:00`)
  if (nextDay) date.setDate(date.getDate() + 1)
  return date.toISOString()
}

function PrintJobs() {
  const { can, user } = useAuth()
  const cache = useQueryClient()
  const allowed = can("printers:read") && can("printers:details")
  const [page, setPage] = useState(0)
  const [printer, setPrinter] = useState("")
  const [group, setGroup] = useState("")
  const [state, setState] = useState("")
  const [search, setSearch] = useState("")
  const [since, setSince] = useState("")
  const [until, setUntil] = useState("")
  const filters = { printer, group, state, search, since, until }
  const ranges = periods()
  const period =
    !since && !until
      ? ""
      : (ranges.find(([, , from, to]) => from === since && to === until)?.[0] ??
        "custom")
  const reset = <T,>(setter: (value: T) => void) => {
    return (value: T) => {
      setter(value)
      setPage(0)
    }
  }
  const printers = useQuery({
    queryKey: ["print-jobs", "printers"],
    queryFn: async () =>
      (await PrintersService.readDashboard({ query: { limit: 100 } })).data,
    enabled: allowed,
    staleTime: 60_000,
  })
  const jobs = useQuery({
    queryKey: ["print-jobs", page, filters],
    queryFn: async ({ signal }) =>
      (
        await PrintersService.listAllPrintJobs({
          query: {
            skip: page * PAGE_SIZE,
            limit: PAGE_SIZE,
            ...(printer ? { printer_id: printer } : {}),
            ...(group ? { group } : {}),
            ...(state ? { state: state as State } : {}),
            ...(search ? { search } : {}),
            ...(since ? { since: dayStart(since) } : {}),
            ...(until ? { until: dayStart(until, true) } : {}),
          },
          signal,
        })
      ).data,
    enabled: allowed,
    refetchInterval: 30_000,
  })
  const media = usePrintMedia(jobs.data?.data.map((job) => job.id) ?? [])
  if (!allowed) return <p>You do not have permission to view print history.</p>
  const totals = jobs.data?.totals
  return (
    <div className="space-y-6">
      <PageHeader
        title="Print history"
        description="Recorded prints of all printers with filament, energy and cost."
        actions={
          <div className="flex flex-wrap gap-2">
            {user?.is_superuser && (
              <CsvImport
                title="Import prints from CSV"
                noun="prints"
                description={
                  <>
                    Header row with <code>printer</code> (name),{" "}
                    <code>filename</code> and <code>started_at</code>; optional{" "}
                    <code>finished_at</code>, <code>state</code> (completed,
                    failed, cancelled), <code>print_hours</code>,{" "}
                    <code>filament_mm</code>, <code>material_g</code>,{" "}
                    <code>material</code>, <code>energy_kwh</code>. Times in ISO
                    format (without offset: UTC). This page&apos;s CSV export
                    can be imported as is. Prints already recorded are skipped;
                    filament is not booked to the spool inventory.
                  </>
                }
                upload={async (file, dryRun) =>
                  (
                    await PrintersService.importHistoryCsv({
                      body: { file },
                      query: { dry_run: dryRun },
                    })
                  ).data
                }
                onImported={() =>
                  void cache.invalidateQueries({ queryKey: ["print-jobs"] })
                }
              />
            )}
            <CsvExportButton
              name="print-jobs"
              fetch={async () =>
                (
                  await PrintersService.exportPrintJobs({
                    query: {
                      ...(printer ? { printer_id: printer } : {}),
                      ...(group ? { group } : {}),
                      ...(state ? { state: state as State } : {}),
                      ...(search ? { search } : {}),
                      ...(since ? { since: dayStart(since) } : {}),
                      ...(until ? { until: dayStart(until, true) } : {}),
                    },
                    responseType: "blob",
                  })
                ).data
              }
            />
          </div>
        }
      />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
        <div className="space-y-2">
          <Label htmlFor="jobs-printer">Printer</Label>
          <SearchableSelect
            id="jobs-printer"
            value={printer}
            onValueChange={reset(setPrinter)}
            options={[
              { value: "", label: "All printers" },
              ...(printers.data?.data ?? []).map((item) => ({
                value: item.id,
                label: item.name,
                description: item.group ?? undefined,
              })),
            ]}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="jobs-group">Group</Label>
          <GroupSelect
            id="jobs-group"
            value={group}
            onChange={reset(setGroup)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="jobs-state">State</Label>
          <NativeSelect
            id="jobs-state"
            value={state}
            onChange={(event) => reset(setState)(event.target.value)}
          >
            <option value="">All states</option>
            {Object.entries(STATES).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-2">
          <Label htmlFor="jobs-period">Period</Label>
          <NativeSelect
            id="jobs-period"
            value={period}
            onChange={(event) => {
              const range = ranges.find(([key]) => key === event.target.value)
              if (event.target.value === "custom") return
              setSince(range?.[2] ?? "")
              setUntil(range?.[3] ?? "")
              setPage(0)
            }}
          >
            <option value="">All time</option>
            {ranges.map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
            {period === "custom" && (
              <option value="custom">Custom range</option>
            )}
          </NativeSelect>
        </div>
        <div className="space-y-2">
          <Label htmlFor="jobs-since">From</Label>
          <Input
            id="jobs-since"
            type="date"
            value={since}
            onChange={(event) => reset(setSince)(event.target.value)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="jobs-until">To</Label>
          <Input
            id="jobs-until"
            type="date"
            value={until}
            onChange={(event) => reset(setUntil)(event.target.value)}
          />
        </div>
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor="jobs-search">File name</Label>
          <Input
            id="jobs-search"
            value={search}
            placeholder="Search file names"
            onChange={(event) => reset(setSearch)(event.target.value)}
          />
        </div>
      </div>
      {totals && totals.prints > 0 && (
        <dl
          className="grid gap-3 text-sm sm:grid-cols-3 lg:grid-cols-6"
          aria-label="Totals"
        >
          {[
            ["Prints", `${totals.prints}`],
            ["Completed / failed", `${totals.completed} / ${totals.failed}`],
            ["Print time", duration(totals.hours * 3600)],
            ["Filament", `${(totals.material_g / 1000).toFixed(2)} kg`],
            ["Energy", `${totals.energy_kwh.toFixed(2)} kWh`],
            ["Cost", formatMoney(totals.cost, totals.currency)],
          ].map(([label, value]) => (
            <div key={label} className="rounded-md border p-3">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="text-lg font-semibold tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
      )}
      {!!totals?.without_cost && (
        <p className="text-xs text-muted-foreground">
          {totals.without_cost} prints have no cost yet and are not included in
          filament, energy and cost (Printers → Costs &amp; energy → Calculate
          missing).
        </p>
      )}
      <QueryState
        pending={jobs.isPending}
        error={jobs.isError}
        loadingMessage="Loading print history…"
        skeleton="table"
        errorMessage="Unable to load print history."
        onRetry={() => void jobs.refetch()}
      />
      {jobs.data?.count === 0 && (
        <EmptyState
          icon={History}
          title="No prints found"
          description="Prints appear here once printers report them."
        />
      )}
      {!!jobs.data?.data.length && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Printer</TableHead>
              <TableHead>File</TableHead>
              <TableHead>State</TableHead>
              <TableHead>Started / finished</TableHead>
              <TableHead>Print time</TableHead>
              <TableHead>Filament</TableHead>
              <TableHead>Energy</TableHead>
              <TableHead>Cost</TableHead>
              {media.size > 0 && <TableHead>Camera</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {jobs.data.data.map((job) => (
              <TableRow key={job.id}>
                <TableCell>
                  <Link
                    to="/printer-dashboard/$printerId"
                    params={{ printerId: job.printer_id }}
                    className="hover:underline"
                  >
                    {job.printer_name}
                  </Link>
                </TableCell>
                <TableCell className="max-w-64 whitespace-normal break-words">
                  {job.filename || "—"}
                </TableCell>
                <TableCell>{STATES[job.state as State] ?? job.state}</TableCell>
                <TableCell>
                  <div>{formatTimestamp(job.started_at)}</div>
                  <div className="text-xs text-muted-foreground">
                    {formatTimestamp(job.finished_at)}
                  </div>
                </TableCell>
                <TableCell>{duration(job.print_duration)}</TableCell>
                <TableCell>
                  {job.cost?.material_g != null
                    ? `${job.cost.material_g.toFixed(1)} g`
                    : job.filament_used_mm != null
                      ? `${(job.filament_used_mm / 1000).toFixed(2)} m`
                      : "—"}
                </TableCell>
                <TableCell>
                  {job.cost?.energy_kwh != null ? (
                    <>
                      <div>{job.cost.energy_kwh.toFixed(3)} kWh</div>
                      <div className="text-xs text-muted-foreground">
                        {job.cost.energy_source}
                      </div>
                    </>
                  ) : (
                    "—"
                  )}
                </TableCell>
                <TableCell>
                  <CostValue cost={job.cost} />
                </TableCell>
                {media.size > 0 && (
                  <TableCell>
                    <PrintMediaButtons media={media.get(job.id)} />
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {jobs.data && (
        <Pager
          page={page}
          onPageChange={setPage}
          count={jobs.data.count}
          pageSize={PAGE_SIZE}
          noun="prints"
          busy={jobs.isFetching}
          hideWhenSinglePage
        />
      )}
    </div>
  )
}
