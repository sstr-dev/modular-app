import { Thermometer, Wifi, WifiOff } from "lucide-react"
import { statusVariant } from "@/components/Common/StatusBadge"
import {
  PRINTER_STATES,
  type Printer,
  temperatureName,
} from "@/components/Printers/Details/shared"
import { Badge } from "@/components/ui/badge"
import { Progress as ProgressBar } from "@/components/ui/progress"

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
        {PRINTER_STATES[printer.state] ?? "Unknown"}
        {!live && printer.state !== "unknown" ? " (last known)" : ""}
      </Badge>
      {!printer.is_active && <Badge variant="secondary">Decommissioned</Badge>}
      {printer.is_active && printer.is_held && (
        <Badge variant="warning">Held</Badge>
      )}
    </div>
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
