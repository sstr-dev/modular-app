import { useQuery } from "@tanstack/react-query"
import { LoaderCircle, RefreshCw } from "lucide-react"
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
  active_tool: string | null
  filament_used_mm: number | null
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
  return (
    <div className="flex flex-wrap gap-2">
      <Badge variant={live ? "secondary" : "outline"}>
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
export function Readings({ printer }: { printer: Printer }) {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-muted-foreground">
      {printer.temperatures.map((t) => (
        <span key={t.name}>
          {["heater_bed", "bed"].includes(t.name)
            ? "Bed"
            : ["extruder", "nozzle"].includes(t.name)
              ? "Nozzle"
              : t.name}
          : {t.current?.toFixed(1) ?? "—"} / {t.target?.toFixed(0) ?? "—"} °C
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
  return (
    <Tabs key={printer.id} defaultValue="status" className="gap-4">
      <TabsList className="w-full" aria-label="Printer details">
        <TabsTrigger value="status">Status</TabsTrigger>
        <TabsTrigger value="material">Material</TabsTrigger>
        <TabsTrigger value="history">Job history</TabsTrigger>
        <TabsTrigger value="info">Printer info</TabsTrigger>
      </TabsList>
      <TabsContent value="status" className="space-y-5">
        <PrinterFields
          values={{
            File: printer.filename,
            "Print time":
              printer.print_duration == null
                ? null
                : `${Math.floor(printer.print_duration / 3600)}h ${Math.floor(printer.print_duration / 60) % 60}m`,
            "Last update": printer.observed_at
              ? formatTimestamp(printer.observed_at)
              : null,
          }}
        />
        <Progress printer={printer} />
        <Readings printer={printer} />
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
