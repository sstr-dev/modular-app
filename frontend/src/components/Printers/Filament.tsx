import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { type FilamentLibrary, PrintersService } from "@/client"
import {
  filamentsReadLibraryOptions,
  printersListLogQueryKey,
  printersListPrintersQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { Badge } from "@/components/ui/badge"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import { Progress as ProgressBar } from "@/components/ui/progress"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import type { Printer } from "./PrinterDetails"

/** Filament library; cached long since it rarely changes. */
export function useFilamentLibrary() {
  const { can } = useAuth()
  return useQuery({
    ...filamentsReadLibraryOptions(),
    enabled: can("printers:read"),
    staleTime: 60_000,
  })
}

export function colorHex(
  library: FilamentLibrary | undefined,
  material?: string | null,
  color?: string | null,
): string | null {
  if (!library || !material || !color) return null
  const type = library.types.find((item) => item.name === material)
  return (
    library.colors.find(
      (item) => item.type_id === type?.id && item.name === color,
    )?.hex_color ?? null
  )
}

export function Swatch({ hex }: { hex: string | null }) {
  return (
    <span
      aria-hidden="true"
      className="inline-block size-3 shrink-0 rounded-full border"
      style={hex ? { backgroundColor: hex } : undefined}
    />
  )
}

/** "PLA · Red" with swatch, or nothing when no filament is recorded. */
export function LoadedFilament({ printer }: { printer: Printer }) {
  const library = useFilamentLibrary()
  if (!printer.loaded_material) return null
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <Swatch
        hex={colorHex(
          library.data,
          printer.loaded_material,
          printer.loaded_color,
        )}
      />
      {[printer.loaded_material, printer.loaded_color]
        .filter(Boolean)
        .join(" · ")}
    </span>
  )
}

/** Select material and color from the library; operators only. */
export function LoadedFilamentEditor({ printer }: { printer: Printer }) {
  const library = useFilamentLibrary()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [material, setMaterial] = useState(printer.loaded_material ?? "")
  const [color, setColor] = useState(printer.loaded_color ?? "")
  const type = library.data?.types.find((item) => item.name === material)
  const colors =
    library.data?.colors.filter((item) => item.type_id === type?.id) ?? []
  const save = useMutation({
    mutationFn: () =>
      PrintersService.setMaterial({
        path: { printer_id: printer.id },
        body: { material: material || null, color: color || null },
      }),
    onSuccess: () => {
      showSuccessToast("Loaded filament saved")
      void invalidate(cache, [
        ["printer-dashboard"],
        allOf(printersListLogQueryKey),
        allOf(printersListPrintersQueryKey),
      ])
    },
    onError: handleError.bind(showErrorToast),
  })
  const unchanged =
    material === (printer.loaded_material ?? "") &&
    color === (printer.loaded_color ?? "")
  if (library.data && !library.data.types.length)
    return (
      <p className="text-sm text-muted-foreground">
        The filament library is empty. An administrator can add materials under
        Filament library.
      </p>
    )
  return (
    <form
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate()
      }}
    >
      <div className="space-y-2">
        <Label htmlFor="loaded-material">Loaded material</Label>
        <NativeSelect
          id="loaded-material"
          value={material}
          onChange={(event) => {
            setMaterial(event.target.value)
            setColor("")
          }}
        >
          <option value="">None</option>
          {library.data?.types.map((item) => (
            <option key={item.id} value={item.name}>
              {item.name}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="space-y-2">
        <Label htmlFor="loaded-color">Color</Label>
        <NativeSelect
          id="loaded-color"
          value={color}
          disabled={!material || !colors.length}
          onChange={(event) => setColor(event.target.value)}
        >
          <option value="">{material ? "Any / unknown" : "—"}</option>
          {colors.map((item) => (
            <option key={item.id} value={item.name}>
              {item.name}
            </option>
          ))}
        </NativeSelect>
      </div>
      <LoadingButton
        type="submit"
        loading={save.isPending}
        disabled={unchanged}
      >
        Save filament
      </LoadingButton>
    </form>
  )
}

/** Material units (e.g. Creality CFS) with slot material, color and remaining amount. */
export function MaterialUnits({ printer }: { printer: Printer }) {
  const slots = printer.material_slots ?? []
  if (!slots.length) return null
  const unitIds = [
    ...new Set([
      ...(printer.material_units ?? []).map((unit) => unit.id),
      ...slots.map((slot) => slot.id.replace(/[A-D]$/, "")),
    ]),
  ]
  return (
    <section className="space-y-3" aria-label="Material units">
      <h3 className="font-medium">Material units</h3>
      <div className="grid gap-4 lg:grid-cols-2">
        {unitIds.map((unitId) => {
          const unit = printer.material_units?.find(
            (item) => item.id === unitId,
          )
          return (
            <div key={unitId} className="space-y-3 rounded-md border p-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-medium">Unit {unitId}</span>
                {unit && (
                  <span className="text-xs text-muted-foreground">
                    {unit.temperature != null &&
                      `${unit.temperature.toFixed(1)} °C`}
                    {unit.temperature != null && unit.humidity != null && " · "}
                    {unit.humidity != null &&
                      `${unit.humidity.toFixed(0)} % humidity`}
                  </span>
                )}
              </div>
              <ul className="space-y-2">
                {slots
                  .filter((slot) => slot.id.startsWith(unitId))
                  .map((slot) => {
                    const empty =
                      !slot.source_material_id &&
                      !slot.color_hex &&
                      slot.remaining_percent == null
                    return (
                      <li key={slot.id} className="space-y-1 text-sm">
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex min-w-0 items-center gap-2">
                            <span className="w-8 font-mono text-xs text-muted-foreground">
                              {slot.id}
                            </span>
                            <Swatch hex={slot.color_hex} />
                            <span className="truncate">
                              {empty
                                ? "Empty"
                                : (slot.material_name ??
                                  (slot.source_material_id
                                    ? `Code ${slot.source_material_id}`
                                    : "Unknown material"))}
                            </span>
                            {printer.active_material_slot === slot.id && (
                              <Badge variant="info">Active</Badge>
                            )}
                          </span>
                          <span className="font-mono text-xs tabular-nums">
                            {slot.remaining_percent != null
                              ? `${Math.round(slot.remaining_percent)} %`
                              : "—"}
                          </span>
                        </div>
                        {slot.remaining_percent != null && (
                          <ProgressBar
                            className="h-1"
                            value={slot.remaining_percent}
                            aria-label={`${slot.id} remaining filament`}
                          />
                        )}
                      </li>
                    )
                  })}
              </ul>
            </div>
          )
        })}
      </div>
      <p className="text-xs text-muted-foreground">
        Reported by the printer from spool tags; untagged spools show no
        material or remaining amount.
      </p>
    </section>
  )
}
