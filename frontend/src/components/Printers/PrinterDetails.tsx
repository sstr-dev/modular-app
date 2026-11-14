import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  Activity,
  Download,
  FileText,
  History,
  Info,
  LoaderCircle,
  NotebookPen,
  RefreshCw,
  Spool,
  Thermometer,
  Wifi,
  WifiOff,
} from "lucide-react"
import { useState } from "react"
import {
  type Dashboard,
  type FilamentUsage,
  type PrintCost,
  type PrinterOverview,
  PrintersService,
} from "@/client"
import {
  printersListLogOptions,
  printersListLogQueryKey,
  printersListPrintJobsOptions,
  printersListPrintJobsQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { Disclosure } from "@/components/Common/Disclosure"
import { EmptyState } from "@/components/Common/EmptyState"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { statusVariant } from "@/components/Common/StatusBadge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { Progress as ProgressBar } from "@/components/ui/progress"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { usePrinterEnergy } from "@/hooks/usePrinterEnergy"
import { allOf } from "@/lib/queryKeys"
import { getRpcClient } from "@/lib/rpc"
import { formatTimestamp, handleError } from "@/utils"
import { CostValue, PowerReading } from "./Costs"
import {
  colorHex,
  LoadedFilamentEditor,
  MaterialUnits,
  printerTool,
  Swatch,
  useFilamentLibrary,
} from "./Filament"
import {
  INVENTORY_LABELS,
  ToolSpool,
  useInventoryStatus,
} from "./SpoolInventory"
export type Printer = PrinterOverview
export type Overview = Dashboard

const states: Record<string, string> = {
  unknown: "Unknown",
  standby: "Idle",
  idle: "Idle",
  printing: "Printing",
  paused: "Paused",
  complete: "Completed",
  completed: "Completed",
  cancelled: "Cancelled",
  error: "Error",
}
const connections = {
  unknown: "No live data",
  online: "Online",
  offline: "Offline",
  stale: "Outdated data",
}
export function Status({
  printer,
  unavailable,
}: {
  printer: Printer
  unavailable: boolean
}) {
  const live = !unavailable && printer.connection === "online"
  const ConnectionIcon = live ? Wifi : WifiOff
  return (
    <div className="flex flex-wrap gap-2">
      <Badge
        variant={unavailable ? "secondary" : statusVariant(printer.connection)}
      >
        <ConnectionIcon aria-hidden="true" className="size-3" />
        {unavailable
          ? "Live data unavailable"
          : connections[printer.connection]}
      </Badge>
      <Badge variant={printer.state === "error" && live ? "danger" : "outline"}>
        {states[printer.state] ?? "Unknown"}
        {!live && printer.state !== "unknown" ? " (last known)" : ""}
      </Badge>
      {!printer.is_active && <Badge variant="secondary">Decommissioned</Badge>}
      {printer.is_active && printer.is_held && (
        <Badge variant="warning">Held</Badge>
      )}
    </div>
  )
}
function temperatureName(name: string): string {
  if (["heater_bed", "bed"].includes(name)) return "Bed"
  if (["extruder", "nozzle"].includes(name)) return "Hotend"
  const extruder = /^extruder(\d+)$/.exec(name)
  if (extruder) return `Hotend ${extruder[1]}`
  return name
    .replace(/^(temperature_sensor|temperature_fan|heater_generic)\s+/, "")
    .replace(/[_-]+/g, " ")
    .trim()
    .replace(/\b\w+\b/g, (word) =>
      ["mcu", "cpu", "rpi", "soc"].includes(word.toLowerCase())
        ? word.toUpperCase()
        : word.charAt(0).toUpperCase() + word.slice(1),
    )
}

export function Readings({ printer }: { printer: Printer }) {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-muted-foreground">
      {printer.temperatures.map((t) => (
        <span
          key={t.name}
          title={t.name}
          className="inline-flex items-center gap-1"
        >
          <Thermometer aria-hidden="true" className="size-3.5 shrink-0" />
          <span>
            {temperatureName(t.name)}: {t.current?.toFixed(1) ?? "—"}
            {t.target != null && ` / ${t.target.toFixed(0)}`} °C
          </span>
        </span>
      ))}
      {!printer.temperatures.length && <span>No temperature data</span>}
    </div>
  )
}
export function Progress({ printer }: { printer: Printer }) {
  if (printer.progress === null) return null
  const percent = Math.round(printer.progress * 100)
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-sm">
        <span>Progress</span>
        <span>{percent}%</span>
      </div>
      <ProgressBar
        aria-label={`${printer.name} print progress`}
        value={percent}
      />
    </div>
  )
}

export function PrinterDetails({
  printer,
  userId,
}: {
  printer: Printer
  userId: string
}) {
  const energy = usePrinterEnergy().get(printer.id)
  const remainingSeconds =
    ["printing", "paused"].includes(printer.state) &&
    printer.estimated_duration != null &&
    printer.print_duration != null
      ? Math.max(0, printer.estimated_duration - printer.print_duration)
      : null
  const observedAt = printer.observed_at ? Date.parse(printer.observed_at) : NaN
  const completionTime =
    remainingSeconds != null &&
    printer.state === "printing" &&
    printer.connection === "online" &&
    Number.isFinite(observedAt)
      ? new Date(observedAt + remainingSeconds * 1000).toISOString()
      : null

  return (
    <Tabs key={printer.id} defaultValue="status" className="gap-4">
      <TabsList
        className="h-auto w-full justify-start gap-2 overflow-x-auto rounded-none border-b bg-transparent p-0 pb-2 [&>button]:flex-none"
        aria-label="Printer details"
      >
        <TabsTrigger value="status">
          <Activity aria-hidden="true" className="size-4" /> Status
        </TabsTrigger>
        <TabsTrigger value="material">
          <Spool aria-hidden="true" className="size-4" /> Material
        </TabsTrigger>
        <TabsTrigger value="history">
          <History aria-hidden="true" className="size-4" /> Job history
        </TabsTrigger>
        <TabsTrigger value="log">
          <NotebookPen aria-hidden="true" className="size-4" /> Log
        </TabsTrigger>
        <TabsTrigger value="info">
          <Info aria-hidden="true" className="size-4" /> Printer info
        </TabsTrigger>
      </TabsList>
      <TabsContent value="status">
        <div className="grid items-start gap-4 lg:grid-cols-3">
          <section
            className={cardVariants({ className: "min-w-0 lg:col-span-2" })}
            aria-label="Current print"
          >
            <h3 className="flex items-center gap-2 border-b px-5 py-4 font-semibold">
              <FileText
                aria-hidden="true"
                className="size-4 text-muted-foreground"
              />
              Current print
            </h3>
            <div className="space-y-6 p-5">
              {printer.message && (
                <p
                  role={printer.state === "error" ? "alert" : "status"}
                  className={`whitespace-pre-wrap break-words rounded-md border p-3 text-sm ${printer.state === "error" ? "border-destructive text-destructive" : "text-muted-foreground"}`}
                >
                  {printer.message}
                </p>
              )}
              <PrinterFields
                values={{
                  File: printer.filename,
                  State: states[printer.state] ?? "Unknown",
                  ...(printer.active_tool
                    ? { "Active tool": printer.active_tool }
                    : {}),
                  ...(printer.current_object
                    ? { "Current object": printer.current_object }
                    : {}),
                  ...(printer.current_layer != null ||
                  printer.total_layers != null
                    ? {
                        Layer: `${printer.current_layer ?? "—"} / ${printer.total_layers ?? "—"}`,
                      }
                    : {}),
                }}
              />
              <Progress printer={printer} />
              <dl className="grid gap-5 sm:grid-cols-2">
                {[
                  [
                    "Print time",
                    printer.print_duration == null
                      ? "—"
                      : `${Math.floor(printer.print_duration / 3600)}h ${Math.floor(printer.print_duration / 60) % 60}m`,
                  ],
                  [
                    "Estimated total duration",
                    printer.estimated_duration == null
                      ? "—"
                      : `${Math.floor(printer.estimated_duration / 3600)}h ${Math.floor(printer.estimated_duration / 60) % 60}m`,
                  ],
                  [
                    "Estimated remaining time",
                    remainingSeconds == null
                      ? "—"
                      : `${Math.floor(remainingSeconds / 3600)}h ${Math.floor(remainingSeconds / 60) % 60}m`,
                  ],
                  [
                    "Estimated completion",
                    completionTime ? formatTimestamp(completionTime) : "—",
                  ],
                ].map(([label, value]) => (
                  <div key={label} className="min-w-0 space-y-2">
                    <dt className="text-xs uppercase tracking-wider text-muted-foreground">
                      {label}
                    </dt>
                    <dd className="break-words font-mono text-sm tabular-nums">
                      {value}
                    </dd>
                  </div>
                ))}
              </dl>
              <PowerReading energy={energy} />
              <p className="border-t pt-4 text-xs text-muted-foreground">
                Last update: {formatTimestamp(printer.observed_at)}
              </p>
            </div>
          </section>
          <section
            className={cardVariants({ className: "min-w-0" })}
            aria-label="Temperatures"
          >
            <h3 className="flex items-center gap-2 border-b px-5 py-4 font-semibold">
              <Thermometer
                aria-hidden="true"
                className="size-4 text-muted-foreground"
              />
              Temperatures
            </h3>
            <div className="grid gap-3 p-5 sm:grid-cols-2">
              {printer.temperatures.map((temperature) => (
                <div
                  key={temperature.name}
                  className="min-w-0 space-y-3 rounded-md border p-3"
                >
                  <p
                    title={temperature.name}
                    className="break-words text-xs uppercase tracking-wider text-muted-foreground"
                  >
                    {temperatureName(temperature.name)}
                  </p>
                  <p className="font-mono text-2xl tabular-nums">
                    {temperature.current?.toFixed(1) ?? "—"}
                    <span className="ml-1 text-xs text-muted-foreground">
                      °C
                    </span>
                  </p>
                  {temperature.target != null && (
                    <p className="text-xs text-muted-foreground">
                      Target: {temperature.target?.toFixed(0) ?? "—"} °C
                    </p>
                  )}
                  {temperature.current != null &&
                    temperature.target != null &&
                    temperature.target > 0 && (
                      <ProgressBar
                        className="h-1"
                        aria-label={`${temperatureName(temperature.name)} target temperature`}
                        max={temperature.target}
                        value={Math.max(
                          0,
                          Math.min(temperature.current, temperature.target),
                        )}
                      />
                    )}
                </div>
              ))}
              {!printer.temperatures.length && (
                <p className="text-sm text-muted-foreground sm:col-span-2">
                  No temperature data
                </p>
              )}
            </div>
          </section>
        </div>
      </TabsContent>
      <TabsContent value="material" className="space-y-6">
        <PrinterTools printer={printer} />
        <PrinterFields
          values={{
            "Active tool": printer.active_tool,
            "Selected material slot": printer.active_material_slot,
            "Last reported material slot": printer.last_material_slot,
            "Filament used (job total)":
              printer.filament_used_mm == null
                ? null
                : `${(printer.filament_used_mm / 1000).toFixed(2)} m`,
          }}
        />
        <MaterialUnits printer={printer} />
      </TabsContent>
      <TabsContent value="history" className="space-y-6">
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
      </TabsContent>
      <TabsContent value="log">
        <PrinterLog printerId={printer.id} />
      </TabsContent>
      <TabsContent value="info">
        <PrinterFields
          values={{
            Model: printer.model || printer.detected_model,
            Group: printer.group,
            "Detected model": printer.detected_model,
            "Detected name": printer.detected_name,
            Firmware: printer.detected_version,
          }}
        />
      </TabsContent>
    </Tabs>
  )
}
function PrinterFields({
  values,
}: {
  values: Record<string, string | null | undefined>
}) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-3 text-sm">
      {Object.entries(values).map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="min-w-0 break-words">{value || "—"}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Tool index from a reported active tool ("extruder" = 0, "extruder2" = 2). */
const activeToolIndex = (name: string | null | undefined) => {
  const match = /^extruder(\d*)$/.exec(name ?? "")
  return match ? Number(match[1] || 0) : null
}

/** Loaded filament and inventory spool per tool (one card per tool on multi-tool printers). */
function PrinterTools({ printer }: { printer: Printer }) {
  const { can } = useAuth()
  const library = useFilamentLibrary()
  const inventory = useInventoryStatus()
  const count = printer.tool_count ?? 1
  const multi = count > 1
  const active = activeToolIndex(printer.active_tool)
  const tools = Array.from({ length: count }, (_, index) =>
    printerTool(printer, index),
  )
  return (
    <section className="space-y-3" aria-label="Loaded filament">
      <h3 className="font-medium">
        {multi ? `Tools (${count})` : "Loaded filament"}
      </h3>
      <p className="text-sm text-muted-foreground">
        Recorded by operators from the filament library; not reported by the
        printer.
        {multi &&
          " Tool numbers match the slicer (T0 is the first tool). Usage per tool comes from the uploaded print file with the same name; tools remapped on the printer are not detected."}
        {inventory.data?.enabled &&
          ` Filament used by recorded prints is booked to each tool's ${inventory.data.label} spool.`}
        {printer.provider === "moonraker" &&
          inventory.data?.provider === "spoolman" &&
          " Leave the spool empty if Moonraker already reports usage to Spoolman itself."}
      </p>
      <div className={multi ? "grid gap-4 xl:grid-cols-2" : "space-y-4"}>
        {tools.map((tool) => (
          <div
            key={tool.index}
            className={multi ? "space-y-3 rounded-md border p-4" : "space-y-4"}
          >
            {multi && (
              <div className="flex items-center gap-2">
                <span className="font-mono font-medium">T{tool.index}</span>
                {active === tool.index && <Badge variant="info">Active</Badge>}
              </div>
            )}
            {can("printers:operate") ? (
              <LoadedFilamentEditor
                // Remount when the saved filament changes; prefixed so it never
                // equals the sibling spool key (both are "null:null" when unset).
                key={`filament:${tool.material}:${tool.color}`}
                printer={printer}
                tool={tool.index}
              />
            ) : (
              <p className="inline-flex items-center gap-1.5 text-sm">
                <Swatch
                  hex={colorHex(library.data, tool.material, tool.color)}
                />
                {[tool.material, tool.color].filter(Boolean).join(" · ") ||
                  "No filament recorded"}
              </p>
            )}
            <ToolSpool
              key={`spool:${tool.spool_provider}:${tool.spool_id}`}
              printer={printer}
              tool={tool.index}
            />
          </div>
        ))}
      </div>
    </section>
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
  ...states,
  failed: "Failed",
  interrupted: "Interrupted",
}
const duration = (seconds: number | null | undefined) =>
  seconds == null
    ? "—"
    : `${Math.floor(seconds / 3600)}h ${Math.floor(seconds / 60) % 60}m`

function JobsTable({ jobs }: { jobs: JobRow[] }) {
  const totals = jobs.some((job) => job.total_duration !== undefined)
  const costs = jobs.some((job) => job.cost !== undefined)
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
              <div>{duration(job.print_duration)}</div>
              {totals && (
                <div className="text-xs text-muted-foreground">
                  {duration(job.total_duration)}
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
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

const PAGE_SIZE = 20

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
      {!!jobs.data?.data.length && <JobsTable jobs={jobs.data.data} />}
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
}

function PrinterLog({ printerId }: { printerId: string }) {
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
