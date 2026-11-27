import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useMemo, useState } from "react"
import {
  AssetsService,
  type InventoryMasterLocation,
  type InventoryMasterManufacturer,
  type StructuredImportResult,
} from "@/client"
import { assetsPreviewInventoryMasterOptions } from "@/client/@tanstack/react-query.gen"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { useAssetMutation } from "./common"
import { EditDialog } from "./EditDialog"

type Usage = "used" | "devices" | "components" | "all"

const usageLabels: Record<Usage, string> = {
  used: "Used by devices or components",
  devices: "Used by devices",
  components: "Used by components only",
  all: "All, including catalog only",
}

const fits = (item: InventoryMasterManufacturer, usage: Usage) =>
  usage === "all"
    ? true
    : usage === "devices"
      ? item.devices > 0
      : usage === "components"
        ? item.devices === 0 && item.components > 0
        : item.devices > 0 || item.components > 0

/** Nothing to do for it: exists here (with the manufacturer role). */
const done = (item: InventoryMasterManufacturer) =>
  item.exists && item.is_manufacturer

const plural = (count: number, word: string) =>
  `${count} ${word}${count === 1 ? "" : "s"}`

function Checklist<T>({
  label,
  items,
  keyOf,
  chosen,
  disabled,
  onToggle,
  render,
}: {
  label: string
  items: T[]
  keyOf: (item: T) => string
  chosen: Set<string>
  disabled: (item: T) => boolean
  onToggle: (keys: string[], on: boolean) => void
  render: (item: T) => React.ReactNode
}) {
  const open = items.filter((item) => !disabled(item)).map(keyOf)
  const all = open.length > 0 && open.every((key) => chosen.has(key))
  return (
    <div className="space-y-2">
      {open.length > 1 && (
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={all}
            onChange={(event) => onToggle(open, event.target.checked)}
          />
          Select all shown ({open.length})
        </label>
      )}
      {items.length ? (
        <ul
          aria-label={label}
          className="max-h-64 divide-y overflow-y-auto rounded-md border text-sm"
        >
          {items.map((item) => (
            <li key={keyOf(item)}>
              <label className="flex items-center gap-2 p-2 hover:bg-muted/50">
                <input
                  type="checkbox"
                  aria-label={keyOf(item)}
                  disabled={disabled(item)}
                  checked={chosen.has(keyOf(item))}
                  onChange={(event) =>
                    onToggle([keyOf(item)], event.target.checked)
                  }
                />
                {render(item)}
              </label>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">Nothing to show.</p>
      )}
    </div>
  )
}

const toggled = (current: Set<string>, keys: string[], on: boolean) => {
  const next = new Set(current)
  for (const key of keys) {
    if (on) next.add(key)
    else next.delete(key)
  }
  return next
}

/**
 * Choose which sites, locations, racks and manufacturers of an external
 * inventory to import: with their use there (devices, installed components,
 * catalog types) and whether they exist here.
 */
export function InventoryMasterDialog({
  system,
  label,
  onClose,
}: {
  system: string
  label: string
  onClose: () => void
}) {
  const cache = useQueryClient()
  const options = assetsPreviewInventoryMasterOptions({ query: { system } })
  const preview = useQuery({ ...options, retry: false })
  const [withDevices, setWithDevices] = useState(true)
  const [hideExisting, setHideExisting] = useState(true)
  const [usage, setUsage] = useState<Usage>("used")
  const [text, setText] = useState("")
  const [places, setPlaces] = useState<Set<string> | null>(null)
  const [makers, setMakers] = useState<Set<string> | null>(null)
  const locations = preview.data?.locations ?? []
  const manufacturers = preview.data?.manufacturers ?? []
  // Preselected: what is missing here and used there.
  const chosenPlaces =
    places ??
    new Set(
      locations
        .filter((item) => !item.exists && (item.devices ?? 0) > 0)
        .map((item) => item.path),
    )
  const chosenMakers =
    makers ??
    new Set(
      manufacturers
        .filter((item) => !done(item) && fits(item, "used"))
        .map((item) => item.name),
    )
  const shownPlaces = locations.filter(
    (item) =>
      (!withDevices || (item.devices ?? 1) > 0) &&
      (!hideExisting || !item.exists),
  )
  const query = text.trim().toLowerCase()
  const shownMakers = manufacturers.filter(
    (item) =>
      fits(item, usage) &&
      (!hideExisting || !done(item)) &&
      (!query || item.name.toLowerCase().includes(query)),
  )
  const counts = useMemo(
    () => ({
      used: manufacturers.filter((item) => fits(item, "used")).length,
      catalog: manufacturers.filter((item) => !fits(item, "used")).length,
    }),
    [manufacturers],
  )
  const save = useAssetMutation(
    async () =>
      (
        await AssetsService.importInventoryMaster({
          body: {
            system,
            locations: [...chosenPlaces],
            manufacturers: [...chosenMakers],
            dry_run: false,
          },
        })
      ).data as StructuredImportResult,
    "Imported",
    () => {
      void cache.invalidateQueries({ queryKey: options.queryKey })
      onClose()
    },
  )
  const total = chosenPlaces.size + chosenMakers.size
  return (
    <EditDialog
      title={`Sites & manufacturers from ${label}`}
      wide
      description={`Choose what to take over. Locations keep their path (parents are created with them); manufacturers become companies with the manufacturer role. Existing entries are kept. ${label} lists ${plural(manufacturers.length, "manufacturer")}, ${counts.used} used by devices or installed components, ${counts.catalog} only in the device type catalog.`}
      pending={save.isPending}
      submitLabel={
        total
          ? `Import ${plural(chosenPlaces.size, "location")}, ${plural(chosenMakers.size, "manufacturer")}`
          : "Close"
      }
      onSubmit={() => {
        if (total) save.mutate(undefined)
        else onClose()
      }}
      onClose={onClose}
    >
      <QueryState
        pending={preview.isPending}
        error={preview.isError}
        loadingMessage={`Reading ${label}…`}
        errorMessage={`Could not read ${label}.`}
        onRetry={() => void preview.refetch()}
      />
      {preview.data && (
        <>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={hideExisting}
              onChange={(event) => setHideExisting(event.target.checked)}
            />
            Hide what exists here already
          </label>
          <section className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-medium">
                Locations{" "}
                <span className="text-sm font-normal text-muted-foreground">
                  ({chosenPlaces.size} of {locations.length} chosen)
                </span>
              </h3>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={withDevices}
                  onChange={(event) => setWithDevices(event.target.checked)}
                />
                Only with devices
              </label>
            </div>
            <Checklist<InventoryMasterLocation>
              label={`${label} locations`}
              items={shownPlaces}
              keyOf={(item) => item.path}
              chosen={chosenPlaces}
              disabled={(item) => item.exists}
              onToggle={(keys, on) =>
                setPlaces(toggled(chosenPlaces, keys, on))
              }
              render={(item) => (
                <span className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                  <span className="break-words">{item.path}</span>
                  <Badge variant="outline">{item.kind}</Badge>
                  {item.devices != null && (
                    <span className="text-xs text-muted-foreground">
                      {plural(item.devices, "device")}
                    </span>
                  )}
                  {item.exists && <Badge variant="secondary">exists</Badge>}
                </span>
              )}
            />
          </section>
          <section className="space-y-2">
            <h3 className="font-medium">
              Manufacturers{" "}
              <span className="text-sm font-normal text-muted-foreground">
                ({chosenMakers.size} chosen)
              </span>
            </h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="master-usage">Show</Label>
                <NativeSelect
                  id="master-usage"
                  value={usage}
                  onChange={(event) => setUsage(event.target.value as Usage)}
                >
                  {Object.entries(usageLabels).map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </NativeSelect>
              </div>
              <div className="space-y-1">
                <Label htmlFor="master-search">Search</Label>
                <Input
                  id="master-search"
                  type="search"
                  value={text}
                  placeholder="Name"
                  onChange={(event) => setText(event.target.value)}
                />
              </div>
            </div>
            <Checklist<InventoryMasterManufacturer>
              label={`${label} manufacturers`}
              items={shownMakers}
              keyOf={(item) => item.name}
              chosen={chosenMakers}
              disabled={done}
              onToggle={(keys, on) =>
                setMakers(toggled(chosenMakers, keys, on))
              }
              render={(item) => (
                <span className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                  <span className="font-medium">{item.name}</span>
                  <span className="text-xs text-muted-foreground">
                    {[
                      item.devices ? plural(item.devices, "device") : null,
                      item.components
                        ? plural(item.components, "component")
                        : null,
                      item.types ? `${item.types} types in catalog` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ") || "unused"}
                  </span>
                  {done(item) ? (
                    <Badge variant="secondary">exists</Badge>
                  ) : item.exists ? (
                    <Badge variant="outline">
                      exists, gets manufacturer role
                    </Badge>
                  ) : null}
                </span>
              )}
            />
            {chosenMakers.size > 0 && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setMakers(new Set())}
              >
                Clear manufacturer choice
              </Button>
            )}
          </section>
        </>
      )}
    </EditDialog>
  )
}
