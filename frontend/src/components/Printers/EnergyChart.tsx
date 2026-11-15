import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Zap } from "lucide-react"
import { useMemo, useState } from "react"
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts"
import type { EnergyHistory } from "@/client"
import { printersFleetEnergyOptions } from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryState } from "@/components/Common/QueryState"
import { formatMoney } from "@/components/Printers/Costs/format"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import {
  type ChartConfig,
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
} from "@/components/ui/chart"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"

// Five validated categorical slots (see --chart-* in index.css); more printers
// fold into "Other" instead of generating extra hues.
const SLOTS = 5
const OTHER = "other"

const kwh = (value: number) =>
  `${value.toLocaleString(undefined, { maximumFractionDigits: value < 10 ? 2 : 1 })} kWh`

const monthLabel = (key: string) => {
  const [year, month] = key.split("-").map(Number)
  return new Date(year, month - 1, 1).toLocaleDateString(undefined, {
    month: "short",
    year: "2-digit",
  })
}

type Series = { key: string; label: string; ids: string[] }

/** Top printers by energy as own series, the rest as "Other". Colors follow
 * the printer's name order so a printer keeps its color while ranks shift. */
function seriesOf(history: EnergyHistory): Series[] {
  const printers = history.printers
  const own = printers.length <= SLOTS ? printers : printers.slice(0, SLOTS - 1)
  const series = [...own]
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((printer) => ({
      key: `p${printer.id.replaceAll("-", "")}`,
      label: printer.name,
      ids: [printer.id],
    }))
  const rest = printers.slice(own.length)
  if (rest.length)
    series.push({
      key: OTHER,
      label: `Other (${rest.length})`,
      ids: rest.map((p) => p.id),
    })
  return series
}

export function EnergyChart({
  group,
  compact = false,
}: {
  group?: string
  compact?: boolean
}) {
  const [months, setMonths] = useState(6)
  const energy = useQuery({
    ...printersFleetEnergyOptions({
      query: { months, ...(group ? { group } : {}) },
    }),
    staleTime: 5 * 60_000,
  })
  const history = energy.data
  const { series, rows, config } = useMemo(() => {
    if (!history) return { series: [], rows: [], config: {} as ChartConfig }
    const series = seriesOf(history)
    const config: ChartConfig = Object.fromEntries(
      series.map((item, index) => [
        item.key,
        {
          label: item.label,
          color:
            item.key === OTHER
              ? "var(--muted-foreground)"
              : `var(--chart-${index + 1})`,
        },
      ]),
    )
    const rows = history.months.map((month) => ({
      month: month.month,
      ...Object.fromEntries(
        series.map((item) => [
          item.key,
          item.ids.reduce((sum, id) => sum + (month.printers[id] ?? 0), 0),
        ]),
      ),
    }))
    return { series, rows, config }
  }, [history])
  const measured = history?.printers.reduce((s, p) => s + p.measured_kwh, 0)
  const visible = compact ? history?.printers.slice(0, 5) : history?.printers

  return (
    <section
      aria-label="Energy per printer"
      className={cardVariants({ className: "min-w-0" })}
    >
      <div className="flex flex-wrap items-end justify-between gap-3 border-b px-5 py-4">
        <div className="space-y-1">
          <h2 className="flex items-center gap-2 font-semibold">
            <Zap className="size-4 text-muted-foreground" aria-hidden />
            Energy per printer
          </h2>
          {history && history.total_kwh > 0 && (
            <p className="text-sm text-muted-foreground tabular-nums">
              <span className="text-2xl font-semibold text-foreground">
                {kwh(history.total_kwh)}
              </span>
              {history.currency &&
                ` · ${formatMoney(history.energy_cost, history.currency)}`}
              {measured != null &&
                ` · ${Math.round((measured / history.total_kwh) * 100)}% measured`}
            </p>
          )}
        </div>
        <div className="flex items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="energy-months" className="text-xs">
              Months
            </Label>
            <NativeSelect
              id="energy-months"
              value={months}
              onChange={(event) => setMonths(Number(event.target.value))}
            >
              {[3, 6, 12, 24].map((count) => (
                <option key={count} value={count}>
                  {count}
                </option>
              ))}
            </NativeSelect>
          </div>
          {compact && (
            <Button asChild variant="outline">
              <Link to="/fleet">Fleet</Link>
            </Button>
          )}
        </div>
      </div>
      <div className="space-y-4 p-5">
        <QueryState
          pending={energy.isPending}
          error={energy.isError}
          loadingMessage="Loading energy…"
          errorMessage="Unable to load the energy history."
          onRetry={() => void energy.refetch()}
        />
        {history && history.printers.length === 0 && (
          <EmptyState
            compact
            icon={Zap}
            title="No energy recorded in this period"
          />
        )}
        {history && history.printers.length > 0 && (
          <>
            <ChartContainer
              config={config}
              className="aspect-auto h-64 w-full"
              aria-label={`Energy per printer and month, last ${months} months`}
            >
              <BarChart data={rows} accessibilityLayer margin={{ top: 16 }}>
                <CartesianGrid vertical={false} />
                <XAxis
                  dataKey="month"
                  tickLine={false}
                  axisLine={false}
                  tickMargin={8}
                  tickFormatter={monthLabel}
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  width={40}
                  tickFormatter={(value: number) => value.toLocaleString()}
                  label={{
                    value: "kWh",
                    position: "top",
                    offset: 6,
                    className: "fill-muted-foreground text-xs",
                  }}
                />
                <ChartTooltip
                  cursor={{ fill: "var(--muted)", opacity: 0.5 }}
                  content={
                    <ChartTooltipContent
                      labelFormatter={(_, payload) =>
                        monthLabel(String(payload?.[0]?.payload?.month ?? ""))
                      }
                      formatter={(value, name, item) => (
                        <div className="flex w-full items-center gap-2">
                          <span
                            className="size-2.5 shrink-0 rounded-[2px]"
                            style={{ background: item.color }}
                          />
                          <span className="text-muted-foreground">
                            {config[String(name)]?.label}
                          </span>
                          <span className="ml-auto font-mono font-medium tabular-nums text-foreground">
                            {kwh(Number(value))}
                          </span>
                        </div>
                      )}
                    />
                  }
                />
                {series.length > 1 && (
                  <ChartLegend content={<ChartLegendContent />} />
                )}
                {series.map((item, index) => (
                  <Bar
                    key={item.key}
                    dataKey={item.key}
                    stackId="energy"
                    fill={`var(--color-${item.key})`}
                    stroke="var(--card)"
                    strokeWidth={2}
                    maxBarSize={48}
                    radius={index === series.length - 1 ? [4, 4, 0, 0] : 0}
                  />
                ))}
              </BarChart>
            </ChartContainer>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="py-1 pr-3 font-normal">Printer</th>
                    <th className="py-1 pr-3 text-right font-normal">Prints</th>
                    <th className="py-1 pr-3 text-right font-normal">Energy</th>
                    <th className="py-1 pr-3 text-right font-normal">
                      Measured
                    </th>
                    <th className="py-1 text-right font-normal">Cost</th>
                  </tr>
                </thead>
                <tbody className="tabular-nums">
                  {visible?.map((printer) => (
                    <tr key={printer.id} className="border-t">
                      <td className="py-1 pr-3">{printer.name}</td>
                      <td className="py-1 pr-3 text-right">{printer.prints}</td>
                      <td className="py-1 pr-3 text-right">
                        {kwh(printer.energy_kwh)}
                      </td>
                      <td className="py-1 pr-3 text-right">
                        {printer.energy_kwh
                          ? `${Math.round((printer.measured_kwh / printer.energy_kwh) * 100)}%`
                          : "—"}
                      </td>
                      <td className="py-1 text-right">
                        {history.currency
                          ? formatMoney(printer.energy_cost, history.currency)
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-xs text-muted-foreground">
              Finished prints by month of completion. Energy comes from the
              smart plug where one is set up, otherwise it is estimated from the
              printer's power draw.
              {history.without_energy > 0 &&
                ` ${history.without_energy} print(s) without energy data are not included.`}
            </p>
          </>
        )}
      </div>
    </section>
  )
}
