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
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import {
  type SearchableOption,
  SearchableSelect,
} from "@/components/Common/SearchableSelect"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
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

const SETTINGS_KEY = ["printer-costs", "settings"]
const PRINTERS_KEY = ["printer-costs", "printers"]

const number = (value: string): number | null =>
  value.trim() === "" ? null : Number(value)

type PrinterRow = {
  power_watts: string
  hourly_rate: string
  energy_entity: string
  power_entity: string
  switch_entity: string
  auto_off: boolean
  auto_off_after_failed: boolean
  auto_off_below_c: string
  auto_off_delay_minutes: string
}

/** Prices and per-printer power/hourly rate for cost calculation (superusers). */
export function PrinterCosts() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Coins />
        Costs &amp; energy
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
          <DialogTitle>Costs &amp; energy</DialogTitle>
          <DialogDescription>
            Power draw, machine rate and smart plug per printer. Prices are set
            in App settings → Costs; recalculate to apply changes to recorded
            prints.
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
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const initialRows = () =>
    Object.fromEntries(
      printers.map((printer) => [
        printer.id,
        {
          power_watts: printer.power_watts?.toString() ?? "",
          hourly_rate: printer.hourly_rate?.toString() ?? "",
          energy_entity: printer.energy_meter?.energy_entity ?? "",
          power_entity: printer.energy_meter?.power_entity ?? "",
          switch_entity: printer.energy_meter?.switch_entity ?? "",
          auto_off: printer.energy_meter?.auto_off ?? false,
          auto_off_after_failed:
            printer.energy_meter?.auto_off_after_failed ?? false,
          auto_off_below_c: String(
            printer.energy_meter?.auto_off_below_c ?? 50,
          ),
          auto_off_delay_minutes: String(
            printer.energy_meter?.auto_off_delay_minutes ?? 5,
          ),
        },
      ]),
    ) as Record<string, PrinterRow>
  const [rows, setRows] = useState(initialRows)
  const save = useMutation({
    mutationFn: async () => {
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
              row.energy_entity || row.power_entity || row.switch_entity
                ? {
                    source: "homeassistant",
                    energy_entity: row.energy_entity || null,
                    power_entity: row.power_entity || null,
                    switch_entity: row.switch_entity || null,
                    auto_off: !!row.switch_entity && row.auto_off,
                    auto_off_after_failed: row.auto_off_after_failed,
                    auto_off_below_c: Number(row.auto_off_below_c) || 50,
                    auto_off_delay_minutes:
                      Number(row.auto_off_delay_minutes) || 0,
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
  return (
    <form
      className="space-y-6"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate()
      }}
    >
      <Tabs defaultValue="printers">
        <TabsList>
          <TabsTrigger value="printers">Printers</TabsTrigger>
          <TabsTrigger value="plugs">Smart plugs</TabsTrigger>
        </TabsList>
        <TabsContent value="printers" className="space-y-4 pt-4">
          <p className="text-sm text-muted-foreground">
            Average power draw while printing (used without an energy meter) and
            machine rate per printer; empty uses the defaults.
          </p>
          {printers.length === 0 && (
            <p className="text-sm text-muted-foreground">No printers yet.</p>
          )}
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
                          placeholder={`Default (${settings[key]})`}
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
        </TabsContent>
        <TabsContent value="plugs" className="pt-4">
          <SmartPlugs
            printers={printers}
            rows={rows}
            saved={initialRows()}
            onChange={(id, row) => setRows({ ...rows, [id]: row })}
          />
        </TabsContent>
      </Tabs>
      <DialogFooter className="flex-wrap gap-2 sm:justify-between">
        <RecalculateButtons />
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

/** Recalculate stored print costs with the saved prices and power values. */
function RecalculateButtons() {
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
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
  return (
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
  )
}

const PRICE_FIELDS = [
  ["currency", "Currency (ISO code)", ""],
  ["energy_price_per_kwh", "Energy price per kWh", "0.001"],
  ["filament_price_per_kg", "Default filament price per kg", "0.01"],
  ["power_watts", "Default power draw (W)", "1"],
  ["hourly_rate", "Default machine rate per hour", "0.01"],
  ["filament_diameter_mm", "Filament diameter (mm)", "0.01"],
] as const

/** Cost prices for the app settings page (superusers). */
export function CostPrices() {
  const settings = useQuery({
    queryKey: SETTINGS_KEY,
    queryFn: async () => (await PrintersService.readSettings()).data,
  })
  return (
    <>
      <QueryState
        pending={settings.isPending}
        error={settings.isError}
        loadingMessage="Loading cost settings…"
        errorMessage="Unable to load cost settings."
        onRetry={() => void settings.refetch()}
      />
      {settings.data && (
        <CostPricesForm
          key={JSON.stringify(settings.data)}
          settings={settings.data}
        />
      )}
    </>
  )
}

function CostPricesForm({ settings }: { settings: CostSettingsInput }) {
  const cache = useQueryClient()
  const { showSuccessToast } = useCustomToast()
  const [values, setValues] = useState(() =>
    Object.fromEntries(
      Object.entries(settings).map(([key, value]) => [key, String(value)]),
    ),
  )
  const [dirty, setDirty] = useState(false)
  useUnsavedChanges(dirty, "cost prices")
  const save = useMutation({
    mutationFn: async () =>
      (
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
      ).data,
    onSuccess: (data) => {
      setDirty(false)
      showSuccessToast("Cost prices saved")
      cache.setQueryData(SETTINGS_KEY, data)
      void cache.invalidateQueries({ queryKey: ["printer-costs"] })
    },
  })
  return (
    <form
      className="max-w-3xl space-y-6"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate()
      }}
    >
      <p className="text-sm text-muted-foreground">
        Each finished print stores its cost: material by weight, energy
        (measured or power × time) and machine time. Changed prices apply to new
        prints; recalculate to update recorded ones. Prices per material are set
        in the filament library, power draw, machine rate and smart plugs per
        printer under Printers → Costs &amp; energy. The machine rate covers
        depreciation and maintenance per print hour.
      </p>
      <fieldset disabled={save.isPending} className="grid gap-4 sm:grid-cols-3">
        {PRICE_FIELDS.map(([name, label, step]) => (
          <div key={name} className="space-y-2">
            <Label htmlFor={`cost-${name}`}>{label}</Label>
            <Input
              id={`cost-${name}`}
              type={name === "currency" ? "text" : "number"}
              min={name === "currency" ? undefined : 0}
              step={step || undefined}
              maxLength={name === "currency" ? 3 : undefined}
              required
              value={values[name]}
              onChange={(event) => {
                setValues({ ...values, [name]: event.target.value })
                setDirty(true)
              }}
            />
          </div>
        ))}
      </fieldset>
      {save.isError && (
        <ErrorNotice>Unable to save the prices. Check the values.</ErrorNotice>
      )}
      <div className="flex flex-wrap justify-between gap-2">
        <RecalculateButtons />
        <LoadingButton type="submit" loading={save.isPending} disabled={!dirty}>
          Save prices
        </LoadingButton>
      </div>
    </form>
  )
}

/** Smart plug per printer: Home Assistant sensors, switch and auto-off. */
function SmartPlugs({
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
    <section className="space-y-4" aria-label="Smart plugs">
      <p className="text-sm text-muted-foreground">
        Finished prints read the plug&apos;s energy meter (or integrate its
        power) from Home Assistant&apos;s history; printers without a meter use
        their power draw. The switch turns the plug on and off from the printer
        page, never while printing.
      </p>
      {status.data && !status.data.enabled && (
        <p className="text-sm text-muted-foreground">
          Not configured: set the Home Assistant URL and token under App
          settings → Home Assistant.
        </p>
      )}
      {status.data?.enabled && !status.data.reachable && (
        <p className="text-sm text-destructive">
          Home Assistant is unreachable: {status.data.error}
        </p>
      )}
      {status.data?.reachable && printers.length === 0 && (
        <p className="text-sm text-muted-foreground">No printers yet.</p>
      )}
      {status.data?.reachable &&
        printers.map((printer) => {
          const row = rows[printer.id]
          const stored = saved[printer.id]
          const unsaved =
            row.energy_entity !== stored.energy_entity ||
            row.power_entity !== stored.power_entity
          const update = (changes: Partial<PrinterRow>) =>
            onChange(printer.id, { ...row, ...changes })
          return (
            <div key={printer.id} className="space-y-3 rounded-md border p-3">
              <div className="flex items-center justify-between gap-2">
                <h4 className="font-medium">{printer.name}</h4>
                <LoadingButton
                  type="button"
                  size="sm"
                  variant="outline"
                  title={
                    unsaved ? "Save first to test the new sensors" : undefined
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
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                {(
                  [
                    ["energy_entity", "energy", "Energy sensor (kWh)"],
                    ["power_entity", "power", "Power sensor (W)"],
                    ["switch_entity", "switch", "Switch"],
                  ] as const
                ).map(([key, kind, label]) => (
                  <div key={key} className="min-w-0 space-y-1">
                    <Label className="text-xs text-muted-foreground">
                      {label}
                    </Label>
                    <SearchableSelect
                      aria-label={`${printer.name} ${label}`}
                      value={row[key]}
                      onValueChange={(value) => update({ [key]: value })}
                      options={options(kind)}
                      placeholder="None"
                      searchPlaceholder="Search entities…"
                    />
                  </div>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
                <div className="flex items-center gap-2">
                  <Checkbox
                    id={`auto-off-${printer.id}`}
                    disabled={!row.switch_entity}
                    checked={!!row.switch_entity && row.auto_off}
                    onCheckedChange={(checked) =>
                      update({ auto_off: checked === true })
                    }
                  />
                  <Label
                    htmlFor={`auto-off-${printer.id}`}
                    className="font-normal"
                    title={
                      row.switch_entity ? undefined : "Choose a switch first"
                    }
                  >
                    Switch off after a completed print
                  </Label>
                </div>
                {row.switch_entity && row.auto_off && (
                  <>
                    <span className="flex items-center gap-1">
                      once the hotend is below
                      <Input
                        aria-label={`${printer.name} switch off below °C`}
                        className="h-8 w-16"
                        type="number"
                        min={20}
                        max={150}
                        value={row.auto_off_below_c}
                        onChange={(event) =>
                          update({ auto_off_below_c: event.target.value })
                        }
                      />
                      °C,
                    </span>
                    <span className="flex items-center gap-1">
                      at the earliest after
                      <Input
                        aria-label={`${printer.name} switch-off delay in minutes`}
                        className="h-8 w-16"
                        type="number"
                        min={0}
                        max={240}
                        value={row.auto_off_delay_minutes}
                        onChange={(event) =>
                          update({ auto_off_delay_minutes: event.target.value })
                        }
                      />
                      min
                    </span>
                    <span className="flex items-center gap-2">
                      <Checkbox
                        id={`auto-off-failed-${printer.id}`}
                        checked={row.auto_off_after_failed}
                        onCheckedChange={(checked) =>
                          update({ auto_off_after_failed: checked === true })
                        }
                      />
                      <Label
                        htmlFor={`auto-off-failed-${printer.id}`}
                        className="font-normal"
                      >
                        also after failed or cancelled prints
                      </Label>
                    </span>
                  </>
                )}
              </div>
            </div>
          )
        })}
    </section>
  )
}
