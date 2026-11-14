import type { Dashboard, PrinterOverview } from "@/client"

export type Printer = PrinterOverview
export type Overview = Dashboard

/** Display names of reported printer and print states. */
export const PRINTER_STATES: Record<string, string> = {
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

/** "3h 25m"; "—" without a value. */
export const formatDuration = (seconds: number | null | undefined) =>
  seconds == null
    ? "—"
    : `${Math.floor(seconds / 3600)}h ${Math.floor(seconds / 60) % 60}m`

export function temperatureName(name: string): string {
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

/** Label/value list; empty values show as a dash. */
export function PrinterFields({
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
