import { FileText, Thermometer } from "lucide-react"
import { PowerReading } from "@/components/Printers/Costs/format"
import { Progress } from "@/components/Printers/Details/PrinterStatus"
import {
  formatDuration,
  PRINTER_STATES,
  type Printer,
  PrinterFields,
  temperatureName,
} from "@/components/Printers/Details/shared"
import { cardVariants } from "@/components/ui/card"
import { Progress as ProgressBar } from "@/components/ui/progress"
import { usePrinterEnergy } from "@/hooks/usePrinterEnergy"
import { formatTimestamp } from "@/utils"

/** Current print, times and temperatures. */
export function StatusTab({ printer }: { printer: Printer }) {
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
              State: PRINTER_STATES[printer.state] ?? "Unknown",
              ...(printer.active_tool
                ? { "Active tool": printer.active_tool }
                : {}),
              ...(printer.current_object
                ? { "Current object": printer.current_object }
                : {}),
              ...(printer.current_layer != null || printer.total_layers != null
                ? {
                    Layer: `${printer.current_layer ?? "—"} / ${printer.total_layers ?? "—"}`,
                  }
                : {}),
            }}
          />
          <Progress printer={printer} />
          <dl className="grid gap-5 sm:grid-cols-2">
            {[
              ["Print time", formatDuration(printer.print_duration)],
              [
                "Estimated total duration",
                formatDuration(printer.estimated_duration),
              ],
              ["Estimated remaining time", formatDuration(remainingSeconds)],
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
                <span className="ml-1 text-xs text-muted-foreground">°C</span>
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
  )
}
