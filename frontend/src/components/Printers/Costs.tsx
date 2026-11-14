import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Coins, Zap } from "lucide-react"
import { useState } from "react"
import {
  type CostSettingsInput,
  type EnergySensor,
  type PrintCost,
  type PrinterCostPublic,
  type PrinterEnergy,
  PrintersService,
} from "@/client"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { QueryState } from "@/components/Common/QueryState"
import {
  type SearchableOption,
  SearchableSelect,
} from "@/components/Common/SearchableSelect"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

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
  if (!energy) return null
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

const SETTINGS_KEY = ["printer-costs", "settings"]
const PRINTERS_KEY = ["printer-costs", "printers"]

const number = (value: string): number | null =>
  value.trim() === "" ? null : Number(value)

type PrinterRow = {
  power_watts: string
  hourly_rate: string
  energy_entity: string
  power_entity: string
}

/** Prices and per-printer power/hourly rate for cost calculation (superusers). */
export function PrinterCosts() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Coins />
        Costs
      </Button>
      {open && <CostsDialog onClose={() => setOpen(false)} />}
    </>
  )
}

function CostsDialog({ onClose }: { onClose: () => void }) {
  const settings = useQuery({
    queryKey: SETTINGS_KEY,
    queryFn: async () => (await PrintersService.readSettings()).data,
  })
  const printers = useQuery({
    queryKey: PRINTERS_KEY,
    queryFn: async () => (await PrintersService.listPrinterCosts()).data,
  })
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>Print costs</DialogTitle>
          <DialogDescription>
            Each finished print stores its cost: material by weight, energy
            (measured or power × time) and machine time. Changed prices apply to
            new prints; recalculate to update recorded ones.
          </DialogDescription>
        </DialogHeader>
        <QueryState
          pending={settings.isPending || printers.isPending}
          error={settings.isError || printers.isError}
          loadingMessage="Loading cost settings…"
          errorMessage="Unable to load cost settings."
          onRetry={() => {
            void settings.refetch()
            void printers.refetch()
          }}
        />
        {settings.data && printers.data && (
          <CostsForm
            settings={settings.data}
            printers={printers.data}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function CostsForm({
  settings,
  printers,
  onClose,
}: {
  settings: CostSettingsInput
  printers: PrinterCostPublic[]
  onClose: () => void
}) {
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [values, setValues] = useState(() =>
    Object.fromEntries(
      Object.entries(settings).map(([key, value]) => [key, String(value)]),
    ),
  )
  const initialRows = () =>
    Object.fromEntries(
      printers.map((printer) => [
        printer.id,
        {
          power_watts: printer.power_watts?.toString() ?? "",
          hourly_rate: printer.hourly_rate?.toString() ?? "",
          energy_entity: printer.energy_meter?.energy_entity ?? "",
          power_entity: printer.energy_meter?.power_entity ?? "",
        },
      ]),
    ) as Record<string, PrinterRow>
  const [rows, setRows] = useState(initialRows)
  const save = useMutation({
    mutationFn: async () => {
      await PrintersService.updateSettings({
        body: {
          currency: values.currency.trim().toUpperCase(),
          energy_price_per_kwh: Number(values.energy_price_per_kwh),
          filament_price_per_kg: Number(values.filament_price_per_kg),
          power_watts: Number(values.power_watts),
          hourly_rate: Number(values.hourly_rate),
          filament_diameter_mm: Number(values.filament_diameter_mm),
        },
      })
      const original = initialRows()
      for (const printer of printers) {
        const row = rows[printer.id]
        const before = original[printer.id]
        if (
          (Object.keys(row) as (keyof PrinterRow)[]).every(
            (key) => row[key] === before[key],
          )
        )
          continue
        await PrintersService.updatePrinterCosts({
          path: { printer_id: printer.id },
          body: {
            power_watts: number(row.power_watts),
            hourly_rate: number(row.hourly_rate),
            energy_meter:
              row.energy_entity || row.power_entity
                ? {
                    source: "homeassistant",
                    energy_entity: row.energy_entity || null,
                    power_entity: row.power_entity || null,
                  }
                : null,
          },
        })
      }
    },
    onSuccess: () => {
      showSuccessToast("Cost settings saved")
      void cache.invalidateQueries({ queryKey: ["printer-costs"] })
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const recalculate = useMutation({
    mutationFn: async (onlyMissing: boolean) =>
      (
        await PrintersService.recalculate({
          query: { only_missing: onlyMissing },
        })
      ).data,
    onSuccess: (data) => {
      showSuccessToast(
        `${data.updated} prints recalculated` +
          (data.measured ? `, ${data.measured} measured` : ""),
      )
      void cache.invalidateQueries()
    },
    onError: handleError.bind(showErrorToast),
  })
  const field = (name: string, label: string, step = "0.01") => (
    <div className="space-y-2">
      <Label htmlFor={`cost-${name}`}>{label}</Label>
      <Input
        id={`cost-${name}`}
        type={name === "currency" ? "text" : "number"}
        min={name === "currency" ? undefined : 0}
        step={name === "currency" ? undefined : step}
        maxLength={name === "currency" ? 3 : undefined}
        required
        value={values[name]}
        onChange={(event) =>
          setValues({ ...values, [name]: event.target.value })
        }
      />
    </div>
  )
  return (
    <form
      className="space-y-6"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate()
      }}
    >
      <div className="grid gap-4 sm:grid-cols-3">
        {field("currency", "Currency (ISO code)")}
        {field("energy_price_per_kwh", "Energy price per kWh", "0.001")}
        {field("filament_price_per_kg", "Default filament price per kg")}
        {field("power_watts", "Default power draw (W)", "1")}
        {field("hourly_rate", "Default machine rate per hour")}
        {field("filament_diameter_mm", "Filament diameter (mm)")}
      </div>
      <p className="text-sm text-muted-foreground">
        Prices per material are set in the filament library. The machine rate
        covers depreciation and maintenance per print hour.
      </p>
      {printers.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Printer</TableHead>
              <TableHead>Power draw (W)</TableHead>
              <TableHead>Machine rate per hour</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {printers.map((printer) => (
              <TableRow key={printer.id}>
                <TableCell>{printer.name}</TableCell>
                {(["power_watts", "hourly_rate"] as const).map((key) => (
                  <TableCell key={key}>
                    <Input
                      type="number"
                      min={0}
                      step={key === "power_watts" ? "1" : "0.01"}
                      aria-label={`${printer.name} ${key === "power_watts" ? "power draw" : "machine rate"}`}
                      placeholder={`Default (${values[key]})`}
                      value={rows[printer.id][key]}
                      onChange={(event) =>
                        setRows({
                          ...rows,
                          [printer.id]: {
                            ...rows[printer.id],
                            [key]: event.target.value,
                          },
                        })
                      }
                    />
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {printers.length > 0 && (
        <EnergyMeters
          printers={printers}
          rows={rows}
          saved={initialRows()}
          onChange={(id, row) => setRows({ ...rows, [id]: row })}
        />
      )}
      <DialogFooter className="flex-wrap gap-2 sm:justify-between">
        <div className="flex flex-wrap gap-2">
          <LoadingButton
            type="button"
            variant="outline"
            loading={recalculate.isPending && recalculate.variables === true}
            disabled={recalculate.isPending}
            onClick={() => recalculate.mutate(true)}
          >
            Calculate missing
          </LoadingButton>
          <LoadingButton
            type="button"
            variant="outline"
            loading={recalculate.isPending && recalculate.variables === false}
            disabled={recalculate.isPending}
            onClick={async () => {
              if (
                await confirm({
                  title: "Recalculate all recorded prints?",
                  description:
                    "Stored costs are replaced using the saved prices and power values.",
                  confirmLabel: "Recalculate",
                })
              )
                recalculate.mutate(false)
            }}
          >
            Recalculate all
          </LoadingButton>
        </div>
        <div className="flex gap-2">
          <Button
            type="button"
            variant="outline"
            disabled={save.isPending}
            onClick={onClose}
          >
            Cancel
          </Button>
          <LoadingButton type="submit" loading={save.isPending}>
            Save
          </LoadingButton>
        </div>
      </DialogFooter>
    </form>
  )
}

/** Smart-plug sensors per printer from Home Assistant. */
function EnergyMeters({
  printers,
  rows,
  saved,
  onChange,
}: {
  printers: PrinterCostPublic[]
  rows: Record<string, PrinterRow>
  saved: Record<string, PrinterRow>
  onChange: (id: string, row: PrinterRow) => void
}) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const status = useQuery({
    queryKey: ["printer-costs", "energy-status"],
    queryFn: async () => (await PrintersService.energyStatus()).data,
  })
  const sensors = useQuery({
    queryKey: ["printer-costs", "energy-sensors"],
    queryFn: async () => (await PrintersService.energySensors()).data,
    enabled: !!status.data?.reachable,
  })
  const test = useMutation({
    mutationFn: async (printerId: string) =>
      (await PrintersService.energyReading({ path: { printer_id: printerId } }))
        .data,
    onSuccess: (data) =>
      showSuccessToast(
        [
          data.energy_kwh != null
            ? `Meter ${data.energy_kwh.toFixed(3)} kWh`
            : data.energy_state != null
              ? `Meter: ${data.energy_state}`
              : null,
          data.power_w != null
            ? `Power ${data.power_w.toFixed(0)} W`
            : data.power_state != null
              ? `Power: ${data.power_state}`
              : null,
        ]
          .filter(Boolean)
          .join(" · ") || "No reading",
      ),
    onError: handleError.bind(showErrorToast),
  })
  const options = (kind: EnergySensor["kind"]): SearchableOption[] => [
    { value: "", label: "None" },
    ...(sensors.data ?? [])
      .filter((sensor) => sensor.kind === kind)
      .map((sensor) => ({
        value: sensor.entity_id,
        label: sensor.name,
        description: `${sensor.entity_id} · ${sensor.state ?? "?"} ${sensor.unit ?? ""}`,
        keywords: [sensor.entity_id],
      })),
  ]
  return (
    <section className="space-y-3" aria-label="Energy meters">
      <div>
        <h3 className="font-semibold">Energy meters (Home Assistant)</h3>
        <p className="text-sm text-muted-foreground">
          Finished prints read the plug&apos;s energy meter (or integrate its
          power) from Home Assistant&apos;s history. Prints on printers without
          a meter use the power draw above.
        </p>
      </div>
      {status.data && !status.data.enabled && (
        <p className="text-sm text-muted-foreground">
          Not configured: set HOMEASSISTANT_URL and HOMEASSISTANT_TOKEN for the
          backend.
        </p>
      )}
      {status.data?.enabled && !status.data.reachable && (
        <p className="text-sm text-destructive">
          Home Assistant is unreachable: {status.data.error}
        </p>
      )}
      {status.data?.reachable && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Printer</TableHead>
              <TableHead>Energy sensor (kWh)</TableHead>
              <TableHead>Power sensor (W)</TableHead>
              <TableHead>Test</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {printers.map((printer) => {
              const row = rows[printer.id]
              const stored = saved[printer.id]
              const unsaved =
                row.energy_entity !== stored.energy_entity ||
                row.power_entity !== stored.power_entity
              return (
                <TableRow key={printer.id}>
                  <TableCell>{printer.name}</TableCell>
                  {(["energy_entity", "power_entity"] as const).map((key) => (
                    <TableCell key={key} className="min-w-56">
                      <SearchableSelect
                        aria-label={`${printer.name} ${key === "energy_entity" ? "energy" : "power"} sensor`}
                        value={row[key]}
                        onValueChange={(value) =>
                          onChange(printer.id, { ...row, [key]: value })
                        }
                        options={options(
                          key === "energy_entity" ? "energy" : "power",
                        )}
                        placeholder="None"
                        searchPlaceholder="Search sensors…"
                      />
                    </TableCell>
                  ))}
                  <TableCell>
                    <LoadingButton
                      type="button"
                      size="sm"
                      variant="outline"
                      title={
                        unsaved
                          ? "Save first to test the new sensors"
                          : undefined
                      }
                      disabled={
                        unsaved ||
                        (!stored.energy_entity && !stored.power_entity) ||
                        test.isPending
                      }
                      loading={test.isPending && test.variables === printer.id}
                      onClick={() => test.mutate(printer.id)}
                    >
                      Read now
                    </LoadingButton>
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      )}
    </section>
  )
}
