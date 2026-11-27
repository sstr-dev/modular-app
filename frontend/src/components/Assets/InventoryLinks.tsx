import { useQuery } from "@tanstack/react-query"
import { ExternalLink, Network, RefreshCw } from "lucide-react"
import { useState } from "react"
import {
  AssetsService,
  type AssetTypePublic,
  type InventoryObject,
  type InventoryRecordResult,
  type StructuredImportResult,
} from "@/client"
import {
  assetsInventorySourcesOptions,
  assetsSearchInventoryOptions,
} from "@/client/@tanstack/react-query.gen"
import { WarningNotice } from "@/components/Common/Notice"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import { useDebounced } from "@/hooks/useIntegrations"
import { getErrorMessage } from "@/utils"
import { locationOptions, useAssetLookups, useAssetMutation } from "./common"
import { EditDialog } from "./EditDialog"
import { InventoryMasterDialog } from "./InventoryMaster"
import { SelectField } from "./Pickers"
import { ImportReport } from "./StructuredImport"

/** What the dialog is for: link to one asset/service, or create many. */
type Purpose = "link" | "assets" | "services"

/** Configured external inventories (NetBox, …); empty without assets:write. */
export function useInventorySources() {
  const { can } = useAuth()
  const sources = useQuery({
    ...assetsInventorySourcesOptions(),
    enabled: can("assets:write"),
    staleTime: 60_000,
    retry: false,
  })
  return sources.data ?? []
}

const facts = (item: InventoryObject) =>
  [
    item.detail,
    [item.manufacturer, item.model].filter(Boolean).join(" "),
    item.platform,
    item.hostname && item.hostname !== item.name
      ? `host ${item.hostname}`
      : null,
    item.serial ? `S/N ${item.serial}` : null,
    item.location,
    item.address,
    item.status && item.status !== "active" ? item.status : null,
  ]
    .filter(Boolean)
    .join(" · ")

// Device role or model words → asset type: preferred type keys first, then
// any type whose key or name matches.
const DEVICE_TYPES: [RegExp, string[], RegExp][] = [
  [
    /switch|router|firewall|gateway|access.?point|\bap\b|network/,
    ["network_device", "network"],
    /network/,
  ],
  [/\bups\b|\bpdu\b|power/, ["ups"], /ups|power/],
  [/printer/, ["printer_3d", "printer"], /print/],
  [/raspberry|\bsbc\b|\bpi\b/, ["sbc"], /single-board|sbc/],
  [/server|storage|nas|hypervisor|host|compute/, ["server"], /server/],
  [
    /client|workstation|laptop|notebook|desktop|windows|macos/,
    ["workstation"],
    /workstation|laptop/,
  ],
]

/** Asset type suggested for an object: containers (LXC) apart from VMs. */
export function suggestType(
  item: InventoryObject,
  kinds: AssetTypePublic[],
): string | undefined {
  const find = (keys: string[], pattern: RegExp) =>
    (
      keys.map((key) => kinds.find((kind) => kind.key === key)).find(Boolean) ??
      kinds.find((kind) =>
        pattern.test(`${kind.key} ${kind.name}`.toLowerCase()),
      )
    )?.id
  const text = [item.detail, item.platform, item.model, item.manufacturer]
    .filter(Boolean)
    .join(" ")
    .toLowerCase()
  if (item.object_type === "virtual_machine")
    return (
      (/lxc|container/.test(text)
        ? find(["container", "lxc"], /lxc|container/)
        : undefined) ?? find(["virtual_machine", "vm"], /virtual|\bvm\b/)
    )
  for (const [role, keys, pattern] of DEVICE_TYPES)
    if (role.test(text)) {
      const found = find(keys, pattern)
      if (found) return found
    }
  // An agent without a telling group or system runs on some computer.
  return item.object_type === "agent" ? find(["server"], /server/) : undefined
}

/** Opens the choice of sites, racks and manufacturers to import. */
function MasterImportButton({
  system,
  label,
}: {
  system: string
  label: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button
        type="button"
        size="sm"
        variant="outline"
        onClick={() => setOpen(true)}
      >
        Import sites &amp; manufacturers…
      </Button>
      {open && (
        <InventoryMasterDialog
          system={system}
          label={label}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

/**
 * Search an external inventory and link an object to the given asset or
 * service, or create assets (devices, VMs) or services from its objects.
 */
export function InventoryDialog({
  assetId,
  serviceId,
  purpose = "link",
  onClose,
}: {
  assetId?: string
  serviceId?: string
  purpose?: Purpose
  onClose: () => void
}) {
  const sources = useInventorySources()
  const { types, locations } = useAssetLookups()
  const recording = purpose !== "link"
  const forServices =
    purpose === "services" || (purpose === "link" && !!serviceId)
  const [system, setSystem] = useState("")
  const [objectType, setObjectType] = useState("")
  const [text, setText] = useState("")
  const [choice, setChoice] = useState("")
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [typeFor, setTypeFor] = useState<Record<string, string>>({})
  const [locationId, setLocationId] = useState("")
  const [result, setResult] = useState<InventoryRecordResult | null>(null)
  const source = sources.find((item) => item.system === system) ?? sources[0]
  const fitting = (source?.object_types ?? []).filter((item) =>
    forServices ? item.key === "service" : item.key !== "service",
  )
  const kind = fitting.find((item) => item.key === objectType) ?? fitting[0]
  const q = useDebounced(text.trim())
  const found = useQuery({
    ...assetsSearchInventoryOptions({
      query: {
        system: source?.system ?? "",
        object_type: kind?.key ?? "",
        q: q || undefined,
        limit: 50,
      },
    }),
    enabled: Boolean(source && kind),
    retry: false,
  })
  const kinds = types.data?.data ?? []
  const items = found.data?.data ?? []
  const label = source?.label ?? "inventory"
  const isService = kind?.key === "service"
  const typeOf = (item: InventoryObject) =>
    typeFor[item.external_id] ?? suggestType(item, kinds) ?? kinds[0]?.id ?? ""
  const link = useAssetMutation(
    () =>
      AssetsService.createInventoryLink({
        body: {
          system: source?.system ?? "",
          object_type: kind?.key ?? "",
          external_id: choice,
          asset_id: assetId ?? null,
          service_id: serviceId ?? null,
        },
      }),
    "Linked",
    onClose,
  )
  const record = useAssetMutation(
    async (chosen: InventoryObject[]) =>
      (
        await AssetsService.recordInventoryLink({
          body: {
            system: source?.system ?? "",
            object_type: kind?.key ?? "",
            items: chosen.map((item) => ({
              external_id: item.external_id,
              type_id: isService ? null : typeOf(item) || null,
            })),
            location_id: locationId || null,
          },
        })
      ).data as InventoryRecordResult,
    "Recorded",
    (data) => {
      setResult(data)
      setSelected(new Set())
    },
  )
  const open = items.filter((item) => !item.link_id)
  const chosen = open.filter((item) => selected.has(item.external_id))
  const toggle = (id: string, on: boolean) =>
    setSelected((current) => {
      const next = new Set(current)
      if (on) next.add(id)
      else next.delete(id)
      return next
    })
  const noun = isService ? "service" : "asset"
  return (
    <EditDialog
      title={
        purpose === "assets"
          ? `Assets from ${label}`
          : purpose === "services"
            ? `Services from ${label}`
            : `Link from ${label}`
      }
      wide
      description={
        purpose === "assets"
          ? `Create assets from ${label}: name, serial number, asset tag, location, manufacturer, model and host name are taken over where ${label} has them; they stay linked and show the current state.`
          : purpose === "services"
            ? `Create technical services from ${label} services; each runs on its device or VM when that is linked to an asset.`
            : `${label} stays the source; the link shows the object's current state and opens it in ${label}.`
      }
      pending={link.isPending || record.isPending}
      submitLabel={
        recording
          ? chosen.length
            ? `Create ${chosen.length} ${noun}${chosen.length === 1 ? "" : "s"}`
            : "Done"
          : "Link"
      }
      onSubmit={() => {
        if (!recording) {
          if (choice) link.mutate(undefined)
        } else if (chosen.length) record.mutate(chosen)
        else onClose()
      }}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        {sources.length > 1 && (
          <div className="space-y-2">
            <Label htmlFor="inventory-system">Source</Label>
            <NativeSelect
              id="inventory-system"
              value={source?.system ?? ""}
              onChange={(event) => {
                setSystem(event.target.value)
                setObjectType("")
                setChoice("")
                setSelected(new Set())
              }}
            >
              {sources.map((item) => (
                <option key={item.system} value={item.system}>
                  {item.label}
                </option>
              ))}
            </NativeSelect>
          </div>
        )}
        {fitting.length > 1 && (
          <div className="space-y-2">
            <Label htmlFor="inventory-kind">Object type</Label>
            <NativeSelect
              id="inventory-kind"
              value={kind?.key ?? ""}
              onChange={(event) => {
                setObjectType(event.target.value)
                setChoice("")
                setSelected(new Set())
              }}
            >
              {fitting.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.label}
                </option>
              ))}
            </NativeSelect>
          </div>
        )}
        {purpose === "assets" && (
          <SelectField
            id="inventory-location"
            label="Location"
            value={locationId}
            onChange={setLocationId}
            options={[
              {
                value: "",
                label: source?.master_data
                  ? `From ${label} (matching site / rack)`
                  : "None",
              },
              ...locationOptions(locations.data?.data ?? []).filter(
                (item) => item.value,
              ),
            ]}
          />
        )}
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor="inventory-search">Search</Label>
          <Input
            id="inventory-search"
            type="search"
            value={text}
            maxLength={200}
            placeholder="Name, serial number, …"
            onChange={(event) => setText(event.target.value)}
          />
        </div>
      </div>
      {purpose === "assets" && source?.master_data && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <MasterImportButton system={source.system} label={label} />
          Run first so assets get their location and manufacturer.
        </div>
      )}
      {purpose === "assets" && !kinds.length && (
        <WarningNotice title="No asset types">
          Create an asset type first (Assets → Types &amp; models).
        </WarningNotice>
      )}
      {result && (result.errors.length > 0 || result.notes.length > 0) && (
        <WarningNotice title={`${result.created.length} recorded`}>
          <ul className="list-disc pl-4">
            {result.errors.map((item) => (
              <li key={`error-${item.external_id}`}>
                {item.name ?? `#${item.external_id}`}: {item.message}
              </li>
            ))}
            {result.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </WarningNotice>
      )}
      {found.isError && (
        <p className="text-sm text-destructive">
          {getErrorMessage(found.error)}
        </p>
      )}
      {found.isPending && source && (
        <p className="text-sm text-muted-foreground">Searching…</p>
      )}
      {found.isSuccess && !items.length && (
        <p className="text-sm text-muted-foreground">Nothing found.</p>
      )}
      {recording && open.length > 1 && (
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={chosen.length === open.length}
            onChange={(event) =>
              setSelected(
                event.target.checked
                  ? new Set(open.map((item) => item.external_id))
                  : new Set(),
              )
            }
          />
          Select all not linked ({open.length})
        </label>
      )}
      {items.length > 0 && (
        <ul
          className="max-h-96 divide-y overflow-y-auto rounded-md border text-sm"
          aria-label={`${label} objects`}
        >
          {items.map((item) => (
            <li
              key={item.external_id}
              className="flex flex-wrap items-center gap-2 p-2 sm:flex-nowrap"
            >
              {recording ? (
                <input
                  type="checkbox"
                  aria-label={item.name}
                  disabled={Boolean(item.link_id)}
                  checked={selected.has(item.external_id)}
                  onChange={(event) =>
                    toggle(item.external_id, event.target.checked)
                  }
                />
              ) : (
                <input
                  type="radio"
                  name="inventory-object"
                  aria-label={item.name}
                  disabled={Boolean(item.link_id)}
                  checked={choice === item.external_id}
                  onChange={() => setChoice(item.external_id)}
                />
              )}
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="break-words font-medium">{item.name}</span>
                  {item.linked_to && (
                    <Badge variant="secondary">linked: {item.linked_to}</Badge>
                  )}
                  {item.same_serial && (
                    <Badge
                      variant="outline"
                      title="An asset with this serial number exists: link to it instead of creating another (e.g. a second system of a dual boot)."
                    >
                      same serial: {item.same_serial}
                    </Badge>
                  )}
                </div>
                <div className="text-xs text-muted-foreground">
                  {facts(item)}
                </div>
              </div>
              {purpose === "assets" && !item.link_id && (
                <NativeSelect
                  aria-label={`Asset type for ${item.name}`}
                  wrapperClassName="w-48 shrink-0"
                  value={typeOf(item)}
                  onChange={(event) =>
                    setTypeFor((current) => ({
                      ...current,
                      [item.external_id]: event.target.value,
                    }))
                  }
                >
                  {kinds.map((type) => (
                    <option key={type.id} value={type.id}>
                      {type.name}
                    </option>
                  ))}
                </NativeSelect>
              )}
              {item.url && (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-muted-foreground hover:text-foreground"
                  aria-label={`Open ${item.name} in ${label}`}
                >
                  <ExternalLink className="size-4" />
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </EditDialog>
  )
}

/** Button for the asset or service list: create them from an inventory. */
export function InventoryRecordButton({
  purpose = "assets",
}: {
  purpose?: Exclude<Purpose, "link">
}) {
  const sources = useInventorySources()
  const [open, setOpen] = useState(false)
  const fitting = sources.filter((item) =>
    item.object_types.some((kind) =>
      purpose === "services" ? kind.key === "service" : kind.key !== "service",
    ),
  )
  if (!fitting.length) return null
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Network /> From {fitting.length === 1 ? fitting[0].label : "inventory"}
      </Button>
      {open && (
        <InventoryDialog purpose={purpose} onClose={() => setOpen(false)} />
      )}
    </>
  )
}

/**
 * Fill in empty fields of all linked assets from their inventories: a check
 * first (nothing saved), then apply.
 */
function InventorySyncDialog({ onClose }: { onClose: () => void }) {
  const sources = useInventorySources()
  const [system, setSystem] = useState("")
  const [applied, setApplied] = useState<StructuredImportResult | null>(null)
  const check = useQuery({
    queryKey: ["assets", "inventory-sync-check", system],
    queryFn: async () =>
      (
        await AssetsService.syncInventory({
          body: { system: system || null, dry_run: true },
        })
      ).data as StructuredImportResult,
    retry: false,
    gcTime: 0,
  })
  const apply = useAssetMutation(
    async () =>
      (
        await AssetsService.syncInventory({
          body: { system: system || null, dry_run: false },
        })
      ).data as StructuredImportResult,
    (result) =>
      result.updated
        ? `Filled in fields of ${result.updated} asset${result.updated === 1 ? "" : "s"}`
        : "Nothing to fill in",
    setApplied,
  )
  const result = applied ?? check.data
  const pending = !applied && Boolean(check.data?.updated)
  return (
    <EditDialog
      title="Sync from inventory"
      wide
      description="Fills in what linked assets lack from NetBox, Wazuh, …: serial number, host name, asset tag, model, location, and custom fields of the asset type with the same key (cpu, cpu_cores, vcpu, ram_gb, disk_gb, os). Values that are set stay unchanged."
      pending={apply.isPending}
      submitLabel={
        pending
          ? `Fill in ${check.data?.updated} asset${check.data?.updated === 1 ? "" : "s"}`
          : "Close"
      }
      onSubmit={() => (pending ? apply.mutate(undefined) : onClose())}
      onClose={onClose}
    >
      {sources.length > 1 && !applied && (
        <div className="max-w-xs space-y-2">
          <Label htmlFor="sync-system">Source</Label>
          <NativeSelect
            id="sync-system"
            value={system}
            onChange={(event) => setSystem(event.target.value)}
          >
            <option value="">All</option>
            {sources.map((item) => (
              <option key={item.system} value={item.system}>
                {item.label}
              </option>
            ))}
          </NativeSelect>
        </div>
      )}
      {check.isPending && (
        <p className="text-sm text-muted-foreground">
          Reading the inventories…
        </p>
      )}
      {check.isError && (
        <p className="text-sm text-destructive">
          {getErrorMessage(check.error)}
        </p>
      )}
      {result && <ImportReport result={result} />}
    </EditDialog>
  )
}

/** Button for the asset list: fill in fields from linked inventories. */
export function InventorySyncButton() {
  const sources = useInventorySources()
  const [open, setOpen] = useState(false)
  if (!sources.length) return null
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <RefreshCw /> Sync
      </Button>
      {open && <InventorySyncDialog onClose={() => setOpen(false)} />}
    </>
  )
}

/** Link to the object in its external system (new tab). */
export function ExternalSourceLink({
  url,
  children,
}: {
  url: string
  children: React.ReactNode
}) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 font-medium underline-offset-4 hover:underline"
    >
      {children}
      <ExternalLink className="size-3" aria-hidden="true" />
    </a>
  )
}
