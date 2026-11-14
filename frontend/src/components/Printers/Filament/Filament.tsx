import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { type FilamentLibrary, PrintersService } from "@/client"
import {
  filamentsReadFilamentProfilesOptions,
  filamentsReadLibraryOptions,
  printersListLogQueryKey,
  printersListPrintersQueryKey,
  spoolInventoryReadSpoolsOptions,
  spoolInventoryReadStatusOptions,
} from "@/client/@tanstack/react-query.gen"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import type { Printer } from "@/components/Printers/Details/shared"
import { Badge } from "@/components/ui/badge"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { Progress as ProgressBar } from "@/components/ui/progress"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

/** Filament library; cached long since it rarely changes. */
export function useFilamentLibrary() {
  const { can } = useAuth()
  return useQuery({
    ...filamentsReadLibraryOptions(),
    enabled: can("printers:read"),
    staleTime: 60_000,
  })
}

/**
 * Ids of low-stock spools in the active inventory, with its provider; empty
 * without a reachable Spoolman/FilaMan.
 */
/** Filament profiles (local or synced from the inventory). */
export function useFilamentProfiles() {
  const { can } = useAuth()
  return useQuery({
    ...filamentsReadFilamentProfilesOptions(),
    enabled: can("printers:read"),
    staleTime: 60_000,
  })
}

export function useLowSpools() {
  const { can } = useAuth()
  const status = useQuery({
    ...spoolInventoryReadStatusOptions(),
    enabled: can("printers:read"),
    staleTime: 60_000,
  })
  const ready = !!status.data?.enabled && !!status.data.reachable
  const spools = useQuery({
    ...spoolInventoryReadSpoolsOptions(),
    enabled: ready,
    staleTime: 30_000,
  })
  return {
    provider: ready ? (status.data?.provider ?? null) : null,
    ids: new Set(
      (spools.data ?? [])
        .filter((spool) => spool.low_stock)
        .map((spool) => spool.id),
    ),
  }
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

/** Tool `index` of a printer (tool 0 always exists). */
export function printerTool(printer: Printer, index: number) {
  return (
    printer.tools?.find((tool) => tool.index === index) ?? {
      index,
      material: index === 0 ? printer.loaded_material : null,
      color: index === 0 ? printer.loaded_color : null,
      spool_provider: index === 0 ? printer.spool_provider : null,
      spool_id: index === 0 ? printer.spool_id : null,
      profile_id:
        index === 0 && "profile_id" in printer
          ? ((printer.profile_id as string | null | undefined) ?? null)
          : null,
    }
  )
}

/**
 * "PLA · Red" with swatch, or nothing when no filament is recorded.
 * Multi-tool printers list every loaded tool ("T0 PLA · T2 PETG").
 */
export function LoadedFilament({ printer }: { printer: Printer }) {
  const library = useFilamentLibrary()
  const low = useLowSpools()
  const tools = printer.tools?.length
    ? printer.tools
    : [printerTool(printer, 0)]
  const loaded = tools.filter((tool) => tool.material)
  if (!loaded.length) return null
  const multi = (printer.tool_count ?? 1) > 1
  return (
    <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
      {loaded.map((tool) => (
        <span key={tool.index} className="inline-flex items-center gap-1.5">
          {multi && (
            <span className="font-mono text-xs text-muted-foreground">
              T{tool.index}
            </span>
          )}
          <Swatch hex={colorHex(library.data, tool.material, tool.color)} />
          {[tool.material, tool.color].filter(Boolean).join(" · ")}
          {low.provider &&
            tool.spool_provider === low.provider &&
            tool.spool_id != null &&
            low.ids.has(tool.spool_id) && (
              <Badge
                variant="warning"
                title="The assigned spool is at its low-stock threshold"
              >
                Low
              </Badge>
            )}
        </span>
      ))}
    </span>
  )
}

/** Select a tool's material and color from the library; operators only. */
export function LoadedFilamentEditor({
  printer,
  tool = 0,
}: {
  printer: Printer
  tool?: number
}) {
  const library = useFilamentLibrary()
  const profiles = useFilamentProfiles()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const saved = printerTool(printer, tool)
  const [material, setMaterial] = useState(saved.material ?? "")
  const [color, setColor] = useState(saved.color ?? "")
  const [profileId, setProfileId] = useState(saved.profile_id ?? "")
  const type = library.data?.types.find((item) => item.name === material)
  const colors =
    library.data?.colors.filter((item) => item.type_id === type?.id) ?? []
  const save = useMutation({
    mutationFn: () =>
      PrintersService.setMaterial({
        path: { printer_id: printer.id },
        body: {
          tool,
          material: material || null,
          color: color || null,
          profile_id: profileId || null,
        },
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
    material === (saved.material ?? "") &&
    color === (saved.color ?? "") &&
    profileId === (saved.profile_id ?? "")
  const profileList = profiles.data?.profiles ?? []
  const savedMissing =
    !!saved.profile_id &&
    !profileList.some((profile) => profile.id === saved.profile_id)
  // Choosing a profile fills material and color when the library has them.
  const chooseProfile = (id: string) => {
    setProfileId(id)
    const profile = profileList.find((item) => item.id === id)
    const kind = library.data?.types.find(
      (item) => item.name.toLowerCase() === profile?.material.toLowerCase(),
    )
    if (!profile || !kind) return
    setMaterial(kind.name)
    const match = library.data?.colors.find(
      (item) =>
        item.type_id === kind.id &&
        !!profile.color_name &&
        item.name.toLowerCase() === profile.color_name.toLowerCase(),
    )
    setColor(match?.name ?? "")
  }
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
      <div className="w-48 space-y-2">
        <Label htmlFor={`loaded-material-${tool}`}>Loaded material</Label>
        <SearchableSelect
          id={`loaded-material-${tool}`}
          value={material}
          onValueChange={(next) => {
            setMaterial(next)
            setColor("")
          }}
          options={[
            { value: "", label: "None" },
            ...(library.data?.types ?? []).map((item) => ({
              value: item.name,
              label: item.name,
            })),
          ]}
          searchPlaceholder="Search materials…"
          emptyMessage="No matching material."
        />
      </div>
      <div className="w-56 space-y-2">
        <Label htmlFor={`loaded-color-${tool}`}>Color</Label>
        <SearchableSelect
          id={`loaded-color-${tool}`}
          value={color}
          disabled={!material || !colors.length}
          onValueChange={setColor}
          options={[
            { value: "", label: material ? "Any / unknown" : "—" },
            ...colors.map((item) => ({
              value: item.name,
              label: item.name,
              icon: <Swatch hex={item.hex_color} />,
              keywords: item.hex_color ? [item.hex_color] : [],
            })),
          ]}
          searchPlaceholder="Search colors…"
          emptyMessage="No matching color."
        />
      </div>
      {(profileList.length > 0 || saved.profile_id) && (
        <div className="w-64 space-y-2">
          <Label htmlFor={`loaded-profile-${tool}`}>Filament profile</Label>
          <SearchableSelect
            id={`loaded-profile-${tool}`}
            value={profileId}
            onValueChange={chooseProfile}
            options={[
              { value: "", label: "None" },
              ...(savedMissing && saved.profile_id
                ? [{ value: saved.profile_id, label: "Removed profile" }]
                : []),
              ...profileList.map((profile) => ({
                value: profile.id,
                label: profile.name,
                description: [
                  profile.manufacturer,
                  profile.material,
                  profile.color_name,
                ]
                  .filter(Boolean)
                  .join(" · "),
                icon: <Swatch hex={profile.color_hex ?? null} />,
              })),
            ]}
            searchPlaceholder="Search profiles…"
            emptyMessage="No matching profile."
          />
        </div>
      )}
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
