import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { type CostSettingsInput, PrintersService } from "@/client"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import {
  RecalculateButtons,
  SETTINGS_KEY,
} from "@/components/Printers/Costs/PrinterCosts"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"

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
