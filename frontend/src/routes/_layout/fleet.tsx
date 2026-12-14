import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { AlertTriangle, Clock, Maximize, Minimize } from "lucide-react"
import { type ReactNode, useEffect, useRef, useState } from "react"
import type { FleetPrinter } from "@/client"
import { printersFleetSummaryOptions } from "@/client/@tanstack/react-query.gen"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { EmptyState } from "@/components/Common/EmptyState"
import { WarningNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { statusVariant } from "@/components/Common/StatusBadge"
import { EnergyChart } from "@/components/Printers/EnergyChart"
import { FleetHistory } from "@/components/Printers/FleetHistory"
import { GroupSelect } from "@/components/Printers/Groups"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { Progress } from "@/components/ui/progress"
import useAuth from "@/hooks/useAuth"
import { cn } from "@/lib/utils"

export const Route = createFileRoute("/_layout/fleet")({
  staticData: { breadcrumb: "Fleet" },
  component: Fleet,
  head: () => ({ meta: [{ title: "Fleet" }] }),
})

const REFRESH_SECONDS = 15
const periods = [
  [24, "Last 24 hours"],
  [24 * 7, "Last 7 days"],
  [24 * 30, "Last 30 days"],
] as const
const stateTiles = [
  ["printing", "Printing", "text-info"],
  ["idle", "Idle", "text-success"],
  ["paused", "Paused", "text-warning"],
  ["error", "Error", "text-danger"],
  ["offline", "Offline", "text-muted-foreground"],
] as const
const reasons: Record<string, string> = {
  confirm: "Confirm plate",
  error: "Error",
  paused: "Paused",
  held: "Held",
  offline: "Offline",
  maintenance: "Maintenance due",
}

const hoursMinutes = (seconds: number | null | undefined) =>
  seconds == null
    ? "—"
    : `${Math.floor(seconds / 3600)}h ${Math.floor(seconds / 60) % 60}m`
const percent = (value: number | null | undefined) =>
  value == null
    ? "—"
    : `${(value * 100).toFixed(value > 0 && value < 0.1 ? 1 : 0)}%`

function Fleet() {
  const { can } = useAuth()
  const [group, setGroup] = useState("")
  const [period, setPeriod] = useState(24)
  const [fullscreen, setFullscreen] = useState(false)
  const board = useRef<HTMLDivElement>(null)
  const summary = useQuery({
    ...printersFleetSummaryOptions({
      query: { period_hours: period, ...(group ? { group } : {}) },
    }),
    enabled: can("printers:read"),
    refetchInterval: REFRESH_SECONDS * 1000,
  })
  useEffect(() => {
    const sync = () => setFullscreen(document.fullscreenElement !== null)
    document.addEventListener("fullscreenchange", sync)
    return () => document.removeEventListener("fullscreenchange", sync)
  }, [])
  if (!can("printers:read"))
    return <p>You do not have permission to view printers.</p>
  const data = summary.data
  return (
    <div
      ref={board}
      className={cn(
        "space-y-6",
        fullscreen && "overflow-y-auto bg-background p-8",
      )}
    >
      <PageHeader
        title="Fleet"
        description="Live fleet status and recorded print statistics, e.g. for a wall display."
        actions={
          <Button
            variant="outline"
            onClick={() =>
              fullscreen
                ? void document.exitFullscreen()
                : void board.current?.requestFullscreen()
            }
          >
            {fullscreen ? <Minimize /> : <Maximize />}
            {fullscreen ? "Exit full screen" : "Full screen"}
          </Button>
        }
      />
      {!fullscreen && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-2">
            <Label htmlFor="fleet-group">Group</Label>
            <GroupSelect id="fleet-group" value={group} onChange={setGroup} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="fleet-period">Statistics period</Label>
            <NativeSelect
              id="fleet-period"
              value={period}
              onChange={(event) => setPeriod(Number(event.target.value))}
            >
              {periods.map(([hours, label]) => (
                <option key={hours} value={hours}>
                  {label}
                </option>
              ))}
            </NativeSelect>
          </div>
        </div>
      )}
      <LiveFeedback
        updatedAt={summary.dataUpdatedAt}
        fetching={summary.isFetching}
        error={summary.isError || data?.live_available === false}
        interval={REFRESH_SECONDS}
      />
      <QueryState
        pending={summary.isPending}
        error={summary.isError}
        loadingMessage="Loading fleet…"
        errorMessage="Unable to load the fleet summary."
        onRetry={() => void summary.refetch()}
      />
      {data?.live_available === false && (
        <WarningNotice>
          Live printer data is unavailable. State counts may be incomplete.
        </WarningNotice>
      )}
      {data && (
        <>
          <section
            aria-label="Printer states"
            className="grid gap-4 sm:grid-cols-3 xl:grid-cols-6"
          >
            {stateTiles.map(([key, label, color]) => (
              <Tile key={key} label={label}>
                <span className={color}>{data.states[key] ?? 0}</span>
              </Tile>
            ))}
            <Tile label="Held">
              <span className="text-warning">{data.held}</span>
            </Tile>
          </section>
          <p className="text-sm text-muted-foreground">
            {data.active} active printers
            {data.decommissioned
              ? ` · ${data.decommissioned} decommissioned`
              : ""}
          </p>
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <section
              aria-label="Finishing soon"
              className={cardVariants({ className: "min-w-0" })}
            >
              <h2 className="flex items-center gap-2 border-b px-5 py-4 font-semibold">
                <Clock className="size-4 text-muted-foreground" aria-hidden />
                Finishing soon
              </h2>
              <div className="space-y-4 p-5">
                {data.finishing_soon.length === 0 && (
                  <EmptyState compact icon={Clock} title="Nothing printing." />
                )}
                {data.finishing_soon.map((printer) => (
                  <PrinterRow key={printer.id} printer={printer}>
                    <span className="font-mono text-sm tabular-nums">
                      {hoursMinutes(printer.remaining_seconds)}
                    </span>
                  </PrinterRow>
                ))}
              </div>
            </section>
            <section
              aria-label="Needs attention"
              className={cardVariants({ className: "min-w-0" })}
            >
              <h2 className="flex items-center gap-2 border-b px-5 py-4 font-semibold">
                <AlertTriangle
                  className="size-4 text-muted-foreground"
                  aria-hidden
                />
                Needs attention
              </h2>
              <div className="space-y-4 p-5">
                {data.attention.length === 0 && (
                  <EmptyState
                    compact
                    icon={AlertTriangle}
                    title="All printers are fine."
                  />
                )}
                {data.attention.map((printer) => (
                  <PrinterRow key={printer.id} printer={printer}>
                    <Badge
                      variant={
                        printer.reason === "confirm" ||
                        printer.reason === "maintenance"
                          ? "warning"
                          : statusVariant(printer.reason ?? "")
                      }
                    >
                      {reasons[printer.reason ?? ""] ?? printer.reason}
                    </Badge>
                  </PrinterRow>
                ))}
              </div>
            </section>
          </div>
          <section
            aria-label="Print statistics"
            className="grid gap-4 sm:grid-cols-3 xl:grid-cols-6"
          >
            <Tile label="Completed">{data.stats.completed}</Tile>
            <Tile label="Failed">{data.stats.failed}</Tile>
            <Tile label="Success rate">{percent(data.stats.success_rate)}</Tile>
            <Tile label="Utilization">{percent(data.stats.utilization)}</Tile>
            <Tile label="Print time">{`${data.stats.print_hours.toFixed(1)} h`}</Tile>
            <Tile label="Filament">{`${data.stats.filament_m.toFixed(1)} m`}</Tile>
          </section>
          <p className="text-xs text-muted-foreground">
            Statistics: {periods.find(([hours]) => hours === period)?.[1]}, from
            prints recorded by this application.
            {data.stats.cancelled
              ? ` ${data.stats.cancelled} cancelled prints are excluded from the success rate.`
              : ""}
          </p>
          {!fullscreen && <FleetHistory group={group} />}
          {!fullscreen && <EnergyChart group={group} />}
        </>
      )}
    </div>
  )
}

function Tile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={cardVariants({ className: "space-y-2 p-4" })}>
      <p className="text-xs uppercase tracking-wider text-muted-foreground">
        {label}
      </p>
      <p className="font-mono text-3xl tabular-nums">{children}</p>
    </div>
  )
}

function PrinterRow({
  printer,
  children,
}: {
  printer: FleetPrinter
  children: ReactNode
}) {
  const { can } = useAuth()
  const name = can("printers:details") ? (
    <Link
      to="/printer-dashboard/$printerId"
      params={{ printerId: printer.id }}
      className="font-medium hover:underline"
    >
      {printer.name}
    </Link>
  ) : (
    <span className="font-medium">{printer.name}</span>
  )
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          {name}
          <p
            className="truncate text-xs text-muted-foreground"
            title={printer.filename ?? undefined}
          >
            {[printer.group, printer.filename].filter(Boolean).join(" · ") ||
              "—"}
          </p>
        </div>
        {children}
      </div>
      {printer.progress != null && printer.state === "printing" && (
        <Progress
          className="h-1.5"
          aria-label={`${printer.name} print progress`}
          value={Math.round(printer.progress * 100)}
        />
      )}
    </div>
  )
}
