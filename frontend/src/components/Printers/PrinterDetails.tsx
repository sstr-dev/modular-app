import { useQuery } from "@tanstack/react-query"
import {
  Activity,
  FileText,
  History,
  Info,
  LoaderCircle,
  RefreshCw,
  Spool,
  Thermometer,
  Wifi,
  WifiOff,
} from "lucide-react"
import { useState } from "react"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { getRpcClient } from "@/lib/rpc"
import { formatTimestamp } from "@/utils"
export type Printer = {
  id: string
  name: string
  group: string | null
  model: string | null
  detected_model: string | null
  detected_name: string | null
  detected_version: string | null
  connection: "unknown" | "online" | "offline" | "stale"
  message: string | null
  state: string
  observed_at: string | null
  filename: string | null
  progress: number | null
  active_material_slot: string | null
  last_material_slot: string | null
  material_slots: {
    id: string
    source_material_id: string | null
    source_color: string | null
    source_spool_id: string | null
  }[]
  current_layer: number | null
  total_layers: number | null
  current_object: string | null
  active_tool: string | null
  filament_used_mm: number | null
  estimated_duration: number | null
  print_duration: number | null
  temperatures: {
    name: string
    current: number | null
    target: number | null
  }[]
}
export type Overview = {
  data: Printer[]
  count: number
  live_available: boolean
}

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
      <Badge variant={live ? "secondary" : "outline"}>
        <ConnectionIcon aria-hidden="true" className="size-3" />
        {unavailable
          ? "Live data unavailable"
          : connections[printer.connection]}
      </Badge>
      <Badge
        variant={printer.state === "error" && live ? "destructive" : "outline"}
      >
        {states[printer.state] ?? "Unknown"}
        {!live && printer.state !== "unknown" ? " (last known)" : ""}
      </Badge>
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
      <progress
        className="h-2 w-full accent-primary"
        aria-label={`${printer.name} print progress`}
        max={100}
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
        <TabsTrigger value="info">
          <Info aria-hidden="true" className="size-4" /> Printer info
        </TabsTrigger>
      </TabsList>
      <TabsContent value="status">
        <div className="grid items-start gap-4 lg:grid-cols-3">
          <section
            className="min-w-0 rounded-lg border bg-card lg:col-span-2"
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
              <p className="border-t pt-4 text-xs text-muted-foreground">
                Last update: {formatTimestamp(printer.observed_at)}
              </p>
            </div>
          </section>
          <section
            className="min-w-0 rounded-lg border bg-card"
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
                      <progress
                        className="block h-1 w-full accent-primary"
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
      <TabsContent value="material">
        <PrinterFields
          values={{
            "Active tool": printer.active_tool,
            "Selected material slot": printer.active_material_slot,
            "Last reported material slot": printer.last_material_slot,
            "Material slots": printer.material_slots
              ?.map((slot) => slot.id)
              .join(", "),
            "Filament used (job total)":
              printer.filament_used_mm == null
                ? null
                : `${(printer.filament_used_mm / 1000).toFixed(2)} m`,
          }}
        />
      </TabsContent>
      <TabsContent value="history">
        {userId && <PrinterHistoryTab printerId={printer.id} userId={userId} />}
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

type JobHistory = {
  skip: number
  limit: number
  has_more: boolean
  data: {
    id: string
    filename: string
    state: string
    started_at: string | null
    finished_at: string | null
    print_duration: number | null
    total_duration: number | null
    filament_used_mm: number | null
  }[]
}

function PrinterHistoryTab({
  printerId,
  userId,
}: {
  printerId: string
  userId: string
}) {
  const [page, setPage] = useState(0)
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
  const duration = (seconds: number | null) =>
    seconds == null
      ? "—"
      : `${Math.floor(seconds / 3600)}h ${Math.floor(seconds / 60) % 60}m`
  return (
    <section
      className="space-y-4"
      aria-label="Job history"
      aria-busy={history.isFetching}
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-medium">Job history</h3>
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
        errorMessage={history.error?.message || "Unable to load job history."}
        onRetry={() => void history.refetch()}
      />
      {history.data?.data.length === 0 && (
        <p className="text-sm text-muted-foreground">No jobs found.</p>
      )}
      {!!history.data?.data.length && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>File</TableHead>
              <TableHead>State</TableHead>
              <TableHead>Started / finished</TableHead>
              <TableHead>Print / total time</TableHead>
              <TableHead>Filament</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {history.data.data.map((job) => (
              <TableRow key={job.id}>
                <TableCell className="max-w-56 whitespace-normal break-words">
                  {job.filename || "—"}
                </TableCell>
                <TableCell>
                  {{ ...states, failed: "Failed", interrupted: "Interrupted" }[
                    job.state
                  ] ?? "Unknown"}
                </TableCell>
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
                  <div className="text-xs text-muted-foreground">
                    {duration(job.total_duration)}
                  </div>
                </TableCell>
                <TableCell>
                  {job.filament_used_mm == null
                    ? "—"
                    : `${(job.filament_used_mm / 1000).toFixed(2)} m`}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      <div className="flex items-center justify-between gap-2">
        <Button
          variant="outline"
          disabled={page === 0 || history.isFetching}
          onClick={() => setPage(page - 1)}
        >
          Previous
        </Button>
        <span className="text-sm">Page {page + 1}</span>
        <Button
          variant="outline"
          disabled={!history.data?.has_more || history.isFetching}
          onClick={() => setPage(page + 1)}
        >
          Next
        </Button>
      </div>
    </section>
  )
}
