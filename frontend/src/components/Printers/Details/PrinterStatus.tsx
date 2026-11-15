import { PowerOff, Thermometer, Wifi, WifiOff } from "lucide-react"
import type { PrinterEnergy } from "@/client"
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
/** The smart plug is off and the printer does not report (not an error). */
export const isPoweredOff = (
  printer: Printer,
  energy: PrinterEnergy | undefined,
) => energy?.switch_state === "off" && printer.connection !== "online"

export function Status({
  printer,
  unavailable,
  energy,
}: {
  printer: Printer
  unavailable: boolean
  /** Live smart-plug values; a switched-off plug shows "Powered off". */
  energy?: PrinterEnergy
}) {
  const live = !unavailable && printer.connection === "online"
  const off = isPoweredOff(printer, energy)
  const ConnectionIcon = off ? PowerOff : live ? Wifi : WifiOff
  return (
    <div className="flex flex-wrap gap-2">
      <Badge
        variant={
          unavailable || off ? "secondary" : statusVariant(printer.connection)
        }
      >
        <ConnectionIcon aria-hidden="true" className="size-3" />
        {off
          ? "Powered off"
          : unavailable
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
