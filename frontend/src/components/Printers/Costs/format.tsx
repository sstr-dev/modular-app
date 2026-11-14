import { Zap } from "lucide-react"
import type { PrintCost, PrinterEnergy } from "@/client"

/** Amount in the configured currency; small amounts keep more decimals. */
export function formatMoney(
  amount: number | null | undefined,
  currency: string | null | undefined,
): string {
  if (amount == null) return "—"
  const digits = Math.abs(amount) < 1 && amount !== 0 ? 3 : 2
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency: currency || "EUR",
      minimumFractionDigits: 2,
      maximumFractionDigits: digits,
    }).format(amount)
  } catch {
    return `${amount.toFixed(digits)} ${currency ?? ""}`.trim()
  }
}

/** Breakdown of a print cost for tooltips. */
export function costBreakdown(cost: PrintCost): string {
  const money = (value: number | null) => formatMoney(value, cost.currency)
  return [
    cost.material != null
      ? `Material: ${money(cost.material)} (${cost.material_g?.toFixed(1)} g)`
      : "Material: weight unknown",
    cost.energy != null
      ? `Energy: ${money(cost.energy)} (${cost.energy_kwh?.toFixed(3)} kWh, ${cost.energy_source})`
      : null,
    `Machine time: ${money(cost.machine)} (${cost.hours.toFixed(2)} h)`,
  ]
    .filter(Boolean)
    .join("\n")
}

export function CostValue({ cost }: { cost: PrintCost | null | undefined }) {
  if (!cost) return <span className="text-muted-foreground">—</span>
  return (
    <span title={costBreakdown(cost)} className="cursor-help">
      {formatMoney(cost.total, cost.currency)}
      {cost.material == null && (
        <span className="text-xs text-muted-foreground"> *</span>
      )}
    </span>
  )
}

/** Live power of a printer's smart plug and its running print's energy. */
export function PowerReading({ energy }: { energy?: PrinterEnergy }) {
  // Offline printers are not queried; switch-only plugs have no readings.
  if (!energy?.printer_online) return null
  if (energy.power_w == null && energy.meter_kwh == null && !energy.error)
    return null
  if (energy.error)
    return (
      <span
        className="inline-flex items-center gap-1 text-sm text-muted-foreground"
        title={energy.error}
      >
        <Zap aria-hidden="true" className="size-3.5 shrink-0" />
        Power unavailable
      </span>
    )
  return (
    <span
      className="inline-flex items-center gap-1 text-sm text-muted-foreground"
      title={
        energy.meter_kwh != null
          ? `Meter: ${energy.meter_kwh.toFixed(3)} kWh`
          : undefined
      }
    >
      <Zap aria-hidden="true" className="size-3.5 shrink-0" />
      {energy.power_w != null ? `${energy.power_w.toFixed(0)} W` : "— W"}
      {energy.job_energy_kwh != null && (
        <span>
          {" · "}this print {energy.job_energy_kwh.toFixed(2)} kWh (
          {formatMoney(energy.job_energy_cost, energy.currency)})
        </span>
      )}
    </span>
  )
}
