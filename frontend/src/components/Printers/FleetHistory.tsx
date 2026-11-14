import { useQuery } from "@tanstack/react-query"
import { BarChart3 } from "lucide-react"
import { useState } from "react"
import type { FleetMonth } from "@/client"
import { printersFleetHistoryOptions } from "@/client/@tanstack/react-query.gen"
import { QueryState } from "@/components/Common/QueryState"
import { formatMoney } from "@/components/Printers/Costs/format"
import { cardVariants } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"

type Metric = {
  label: string
  value: (month: FleetMonth) => number | null
  format: (month: FleetMonth) => string
}

const metrics: Record<string, Metric> = {
  print_hours: {
    label: "Print hours",
    value: (month) => month.print_hours,
    format: (month) => `${month.print_hours.toFixed(1)} h`,
  },
  prints: {
    label: "Prints",
    value: (month) => month.prints,
    format: (month) => String(month.prints),
  },
  filament_m: {
    label: "Filament",
    value: (month) => month.filament_m,
    format: (month) => `${month.filament_m.toFixed(1)} m`,
  },
  cost: {
    label: "Cost",
    value: (month) => month.cost,
    format: (month) => formatMoney(month.cost, month.currency),
  },
  success_rate: {
    label: "Success rate",
    value: (month) => month.success_rate ?? null,
    format: (month) =>
      month.success_rate == null
        ? "—"
        : `${Math.round(month.success_rate * 100)}%`,
  },
}

const monthLabel = (key: string) => {
  const [year, month] = key.split("-").map(Number)
  return new Date(year, month - 1, 1).toLocaleDateString(undefined, {
    month: "short",
    year: "2-digit",
  })
}

/** Finished prints per month as bars, with the numbers in a table. */
export function FleetHistory({ group }: { group: string }) {
  const [months, setMonths] = useState(12)
  const [metricKey, setMetricKey] = useState("print_hours")
  const metric = metrics[metricKey]
  const history = useQuery({
    ...printersFleetHistoryOptions({
      query: { months, ...(group ? { group } : {}) },
    }),
    staleTime: 5 * 60_000,
  })
  const data = history.data ?? []
  const max = Math.max(
    metricKey === "success_rate" ? 1 : 0,
    ...data.map((month) => metric.value(month) ?? 0),
  )
  return (
    <section
      aria-label="Monthly history"
      className={cardVariants({ className: "min-w-0" })}
    >
      <div className="flex flex-wrap items-end justify-between gap-3 border-b px-5 py-4">
        <h2 className="flex items-center gap-2 font-semibold">
          <BarChart3 className="size-4 text-muted-foreground" aria-hidden />
          Monthly history
        </h2>
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="history-metric" className="text-xs">
              Show
            </Label>
            <NativeSelect
              id="history-metric"
              value={metricKey}
              onChange={(event) => setMetricKey(event.target.value)}
            >
              {Object.entries(metrics).map(([key, item]) => (
                <option key={key} value={key}>
                  {item.label}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="space-y-1">
            <Label htmlFor="history-months" className="text-xs">
              Months
            </Label>
            <NativeSelect
              id="history-months"
              value={months}
              onChange={(event) => setMonths(Number(event.target.value))}
            >
              {[6, 12, 24].map((count) => (
                <option key={count} value={count}>
                  {count}
                </option>
              ))}
            </NativeSelect>
          </div>
        </div>
      </div>
      <div className="space-y-4 p-5">
        <QueryState
          pending={history.isPending}
          error={history.isError}
          loadingMessage="Loading history…"
          errorMessage="Unable to load the monthly history."
          onRetry={() => void history.refetch()}
        />
        {data.length > 0 && (
          <>
            <div
              className="flex h-48 items-end gap-1"
              role="img"
              aria-label={`${metric.label} per month`}
            >
              {data.map((month) => {
                const value = metric.value(month)
                const height = value && max ? (value / max) * 100 : 0
                return (
                  <div
                    key={month.month}
                    className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1"
                    title={`${monthLabel(month.month)}: ${metric.format(month)}`}
                  >
                    <span className="truncate text-[10px] tabular-nums text-muted-foreground">
                      {value ? metric.format(month) : ""}
                    </span>
                    <div
                      className="w-full max-w-10 rounded-t bg-primary/80"
                      style={{ height: `${height}%`, minHeight: value ? 2 : 0 }}
                    />
                    <span className="truncate text-[10px] text-muted-foreground">
                      {monthLabel(month.month)}
                    </span>
                  </div>
                )
              })}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="py-1 pr-3 font-normal">Month</th>
                    <th className="py-1 pr-3 text-right font-normal">Prints</th>
                    <th className="py-1 pr-3 text-right font-normal">
                      Success
                    </th>
                    <th className="py-1 pr-3 text-right font-normal">Hours</th>
                    <th className="py-1 pr-3 text-right font-normal">
                      Filament
                    </th>
                    <th className="py-1 pr-3 text-right font-normal">Energy</th>
                    <th className="py-1 text-right font-normal">Cost</th>
                  </tr>
                </thead>
                <tbody className="tabular-nums">
                  {[...data].reverse().map((month) => (
                    <tr key={month.month} className="border-t">
                      <td className="py-1 pr-3">{monthLabel(month.month)}</td>
                      <td className="py-1 pr-3 text-right">{month.prints}</td>
                      <td className="py-1 pr-3 text-right">
                        {metrics.success_rate.format(month)}
                      </td>
                      <td className="py-1 pr-3 text-right">
                        {month.print_hours.toFixed(1)}
                      </td>
                      <td className="py-1 pr-3 text-right">
                        {`${month.filament_m.toFixed(1)} m`}
                      </td>
                      <td className="py-1 pr-3 text-right">
                        {`${month.energy_kwh.toFixed(1)} kWh`}
                      </td>
                      <td className="py-1 text-right">
                        {month.currency
                          ? formatMoney(month.cost, month.currency)
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-xs text-muted-foreground">
              Finished prints by month of completion. Cost and energy come from
              each print's cost snapshot; prints without one are not included
              there.
            </p>
          </>
        )}
      </div>
    </section>
  )
}
