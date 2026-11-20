import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import {
  Download,
  ExternalLink,
  Nfc,
  Pencil,
  Plus,
  RefreshCw,
  Scale,
  Wand2,
} from "lucide-react"
import { useState } from "react"
import {
  type FilamentProfilePublic,
  type LocalSpoolPublic,
  PrintersService,
  type Spool,
  SpoolInventoryService,
  type SpoolStatus,
} from "@/client"
import {
  filamentsReadFilamentProfilesQueryKey,
  filamentsReadLibraryQueryKey,
  printersListLogQueryKey,
  printersListPrintersQueryKey,
  spoolInventoryReadLocalSpoolsOptions,
  spoolInventoryReadSpoolsOptions,
  spoolInventoryReadStatusesOptions,
  spoolInventoryReadStatusOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import type { Printer } from "@/components/Printers/Details/shared"
import {
  printerTool,
  Swatch,
  useFilamentProfiles,
} from "@/components/Printers/Filament/Filament"
import { ProfileDialogs } from "@/components/Printers/Filament/FilamentProfiles"
import {
  LocalSpoolDialog,
  refreshSpools,
} from "@/components/Printers/Inventory/LocalSpools"
import { WeighSpoolDialog } from "@/components/Printers/Inventory/SpoolWeights"
import { SpoolTagDialog } from "@/components/Printers/Nfc/FilamentTags"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { formatTimestamp, handleError } from "@/utils"

/** Display names of inventory providers stored with spool assignments. */
export const INVENTORY_LABELS: Record<string, string> = {
  spoolman: "Spoolman",
  filaman: "FilaMan",
  local: "Local inventory",
}

/** Inventory in use (FilaMan/Spoolman when configured, else the local one). */
export function useInventoryStatus() {
  const { can } = useAuth()
  return useQuery({
    ...spoolInventoryReadStatusOptions(),
    enabled: can("printers:read"),
    staleTime: 60_000,
  })
}

export function useSpools(enabled: boolean) {
  return useQuery({
    ...spoolInventoryReadSpoolsOptions(),
    enabled,
    staleTime: 30_000,
  })
}

/** State of a spool next to its title: "Opened · 640 g left · Shelf A". */
export const spoolDetails = (spool: Spool) =>
  [
    spool.status && spool.status !== "active" ? spool.status_label : null,
    spool.remaining_weight != null
      ? `${Math.round(spool.remaining_weight)} g left${spool.low_stock ? " (low)" : ""}`
      : null,
    spool.location,
  ]
    .filter(Boolean)
    .join(" · ")

const spoolLabel = (spool: Spool) =>
  [`${spool.title} #${spool.id}`, spoolDetails(spool)]
    .filter(Boolean)
    .join(" · ")

export function useSpoolStatuses(enabled: boolean): SpoolStatus[] {
  const query = useQuery({
    ...spoolInventoryReadStatusesOptions(),
    enabled,
    staleTime: 10 * 60_000,
  })
  return query.data ?? []
}

/** Status of a spool; operators change it here (FilaMan, local). */
function SpoolStatusCell({
  spool,
  statuses,
}: {
  spool: Spool
  statuses: SpoolStatus[]
}) {
  const { can } = useAuth()
  const cache = useQueryClient()
  const { showErrorToast } = useCustomToast()
  const change = useMutation({
    mutationFn: (status: string) =>
      SpoolInventoryService.inventorySetSpoolStatus({
        path: { spool_id: spool.id },
        body: { status },
      }),
    onSuccess: () => void refreshSpools(cache),
    onError: handleError.bind(showErrorToast),
  })
  const label = spool.status_label ?? spool.status ?? "—"
  if (!can("printers:operate") || !spool.status)
    return <Badge variant="secondary">{label}</Badge>
  return (
    <NativeSelect
      aria-label={`Status of spool ${spool.id}`}
      className="h-8 w-32"
      value={change.isPending ? change.variables : spool.status}
      disabled={change.isPending}
      onChange={(event) => change.mutate(event.target.value)}
    >
      {statuses.map((item) => (
        <option key={item.key} value={item.key}>
          {item.label}
        </option>
      ))}
    </NativeSelect>
  )
}

/** Name of the matched profile (its actions are in the row menu). */
function ProfileCell({
  profile,
  missing,
}: {
  profile: FilamentProfilePublic | undefined
  missing: string
}) {
  if (!profile)
    return (
      <span className="text-muted-foreground" title={missing}>
        —
      </span>
    )
  return <span className="whitespace-nowrap">{profile.title}</span>
}

type MenuDialog = "weigh" | "tag" | "spool-tag" | "profile" | null

/**
 * Row actions of a spool (like the user list): edit (local), weigh, open in
 * the leading inventory, and the matched profile's NFC tag and edit dialogs.
 */
function SpoolActionsMenu({
  spool,
  label,
  profile,
  onEdit,
}: {
  spool: Spool
  label: string
  profile: FilamentProfilePublic | undefined
  onEdit?: () => void
}) {
  const { can } = useAuth()
  const [dialog, setDialog] = useState<MenuDialog>(null)
  const operate = can("printers:operate")
  const status = useInventoryStatus()
  const filaman = status.data?.provider === "filaman"
  return (
    <>
      <RowActionsMenu
        label={`Actions for spool ${spool.id}`}
        actions={[
          {
            label: "Edit spool",
            icon: <Pencil />,
            onSelect: onEdit,
            hidden: !onEdit,
          },
          {
            label: "Weigh spool",
            icon: <Scale />,
            onSelect: () => setDialog("weigh"),
            hidden: !operate,
          },
          {
            label: `Open in ${label}`,
            icon: <ExternalLink />,
            href: spool.url ?? undefined,
            hidden: !spool.url,
          },
          {
            label: "Write spool tag",
            icon: <Nfc />,
            onSelect: () => setDialog("spool-tag"),
            hidden: !operate || !filaman,
          },
          {
            label: "NFC tag",
            icon: <Nfc />,
            group: profile ? `Profile ${profile.title}` : undefined,
            onSelect: () => setDialog("tag"),
            hidden: !operate || !profile,
          },
          {
            label: "Edit profile",
            icon: <Pencil />,
            onSelect: () => setDialog("profile"),
            hidden: !operate || !profile,
          },
        ]}
      />
      {dialog === "weigh" && (
        <WeighSpoolDialog
          spool={spool}
          label={label}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "spool-tag" && (
        <SpoolTagDialog spool={spool} onClose={() => setDialog(null)} />
      )}
      {profile && (dialog === "tag" || dialog === "profile") && (
        <ProfileDialogs
          profile={profile}
          dialog={dialog === "tag" ? "tag" : "edit"}
          onClose={() => setDialog(null)}
        />
      )}
    </>
  )
}

/** Last profile sync, pending bookings and references to another inventory. */
function InventoryStatusLine() {
  const status = useInventoryStatus()
  const data = status.data
  if (!data) return null
  const parts = []
  if (data.provider !== "local")
    parts.push(
      <span key="sync">
        Profiles synced{" "}
        {data.last_sync_at ? formatTimestamp(data.last_sync_at) : "never"}
      </span>,
    )
  if (data.pending_usage)
    parts.push(
      <Link
        key="pending"
        to="/filaments"
        search={{ tab: "pending" }}
        className="text-warning underline"
      >
        {data.pending_usage} usage booking{data.pending_usage === 1 ? "" : "s"}{" "}
        pending
      </Link>,
    )
  if (data.foreign_references)
    parts.push(
      <Link
        key="switch"
        to="/filaments"
        search={{ tab: "switch" }}
        className="text-warning underline"
      >
        {data.foreign_references} spool
        {data.foreign_references === 1 ? "" : "s"} of another inventory still
        assigned
      </Link>,
    )
  if (!parts.length) return null
  return (
    <p className="flex flex-wrap gap-x-3 gap-y-1 text-sm text-muted-foreground">
      {parts}
    </p>
  )
}

/** Inventory status, spool list and library import (filament library page). */
export function SpoolInventoryPanel() {
  const { can } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const status = useInventoryStatus()
  const ready = !!status.data?.reachable
  const isLocal = status.data?.provider === "local"
  const [showArchived, setShowArchived] = useState(false)
  // undefined: closed, null: new spool.
  const [editing, setEditing] = useState<LocalSpoolPublic | null>()
  const external = useSpools(ready && !isLocal)
  const localSpools = useQuery({
    ...spoolInventoryReadLocalSpoolsOptions({
      query: { archived: showArchived },
    }),
    enabled: isLocal,
    staleTime: 30_000,
  })
  const spools = isLocal ? localSpools : external
  const statuses = useSpoolStatuses(ready)
  const editable = isLocal && can("printers:operate")
  const profiles = useFilamentProfiles()
  const profileById = new Map(
    (profiles.data?.profiles ?? []).map((profile) => [profile.id, profile]),
  )
  const label = status.data?.label ?? "Spool inventory"
  const importLibrary = useMutation({
    mutationFn: async () =>
      (await SpoolInventoryService.inventoryImportLibrary()).data,
    onSuccess: (counts) => {
      showSuccessToast(
        `Imported ${counts.types_created} materials and ${counts.colors_created} colors`,
      )
      void cache.invalidateQueries({
        queryKey: filamentsReadLibraryQueryKey(),
      })
    },
    onError: handleError.bind(showErrorToast),
  })
  if (!status.data?.enabled) return null
  return (
    <section className="space-y-4" aria-label={label}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <h2 className="font-semibold">{label}</h2>
          {isLocal ? (
            <Badge
              variant="secondary"
              title="Set FilaMan or Spoolman in the app settings to use it instead"
            >
              No FilaMan/Spoolman configured
            </Badge>
          ) : (
            <Badge variant={ready ? "success" : "danger"}>
              {ready
                ? `Connected${status.data.version ? ` · ${status.data.version}` : ""}`
                : "Unreachable"}
            </Badge>
          )}
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={status.isFetching || spools.isFetching}
            onClick={() => {
              void status.refetch()
              if (ready) void spools.refetch()
            }}
          >
            <RefreshCw /> Refresh
          </Button>
          {editable && (
            <Button size="sm" onClick={() => setEditing(null)}>
              <Plus /> Add spool
            </Button>
          )}
          {!isLocal && (
            <LoadingButton
              size="sm"
              disabled={!ready}
              loading={importLibrary.isPending}
              onClick={() => importLibrary.mutate()}
            >
              <Download /> Import materials and colors
            </LoadingButton>
          )}
          {status.data.provider === "filaman" && (
            <FillStandardFieldsButton disabled={!ready} />
          )}
        </div>
      </div>
      {!ready && status.data.error && (
        <p className="text-sm text-muted-foreground">{status.data.error}</p>
      )}
      <InventoryStatusLine />
      {isLocal && (
        <div className="flex items-center gap-2">
          <Checkbox
            id="local-spools-archived"
            checked={showArchived}
            onCheckedChange={(checked) => setShowArchived(checked === true)}
          />
          <Label htmlFor="local-spools-archived" className="font-normal">
            Show archived spools
          </Label>
        </div>
      )}
      {editing !== undefined && (
        <LocalSpoolDialog
          spool={editing}
          onClose={() => setEditing(undefined)}
        />
      )}
      {ready && (
        <>
          <QueryState
            pending={spools.isPending}
            error={spools.isError}
            loadingMessage="Loading spools…"
            skeleton="table"
            errorMessage={`Unable to load spools from ${label}.`}
            onRetry={() => void spools.refetch()}
          />
          {spools.data?.length === 0 && (
            <EmptyState
              compact
              icon={isLocal ? Plus : Download}
              title={isLocal ? "No spools yet. Add one." : "No active spools."}
            />
          )}
          {!!spools.data?.length && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Spool</TableHead>
                  {statuses.length > 0 && <TableHead>Status</TableHead>}
                  <TableHead>Material</TableHead>
                  <TableHead>Remaining</TableHead>
                  <TableHead title="Low-stock threshold in grams; empty uses the material or default value">
                    Low at (g)
                  </TableHead>
                  <TableHead>Location</TableHead>
                  <TableHead title="Purchase price of the spool; prices its filament in print costs">
                    Price
                  </TableHead>
                  <TableHead title="Synced filament profile of the spool's filament">
                    Profile
                  </TableHead>
                  <TableHead>
                    <span className="sr-only">Actions</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {spools.data.map((spool) => (
                  <TableRow key={spool.id}>
                    <TableCell>
                      <span className="inline-flex items-center gap-2">
                        <Swatch hex={spool.color_hex} />
                        <span className="font-medium">{spool.title}</span>
                        <span className="text-xs text-muted-foreground">
                          #{spool.id}
                        </span>
                      </span>
                    </TableCell>
                    {statuses.length > 0 && (
                      <TableCell>
                        <SpoolStatusCell spool={spool} statuses={statuses} />
                      </TableCell>
                    )}
                    <TableCell>{spool.material ?? "—"}</TableCell>
                    <TableCell>
                      {spool.remaining_weight != null
                        ? `${Math.round(spool.remaining_weight)} g`
                        : "—"}
                      {spool.initial_weight
                        ? ` / ${Math.round(spool.initial_weight)} g`
                        : ""}
                      {spool.low_stock && (
                        <Badge variant="warning" className="ml-2">
                          Low
                        </Badge>
                      )}
                      {spool.pending_count > 0 && (
                        <Badge
                          variant="warning"
                          className="ml-2"
                          title="Usage of recent prints not booked yet (see Pending usage)"
                        >
                          {spool.pending_g != null
                            ? `−${Math.round(spool.pending_g)} g pending`
                            : `${spool.pending_count} pending`}
                        </Badge>
                      )}
                    </TableCell>
                    <TableCell>
                      <SpoolThreshold spool={spool} />
                    </TableCell>
                    <TableCell>{spool.location ?? "—"}</TableCell>
                    <TableCell>
                      {spool.price != null ? spool.price.toFixed(2) : "—"}
                    </TableCell>
                    <TableCell>
                      <ProfileCell
                        profile={profileById.get(spool.profile_id ?? "")}
                        missing={
                          isLocal
                            ? "No filament profile"
                            : "Sync the filament profiles to link this spool"
                        }
                      />
                    </TableCell>
                    <TableCell className="text-right">
                      <SpoolActionsMenu
                        spool={spool}
                        label={label}
                        profile={profileById.get(spool.profile_id ?? "")}
                        onEdit={
                          editable
                            ? () => setEditing(spool as LocalSpoolPublic)
                            : undefined
                        }
                      />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          <p className="text-xs text-muted-foreground">
            Assign spools to printer tools in the printer's Material tab.
            Filament used by each recorded print is then booked per tool to the
            assigned spool in {isLocal ? "the local inventory" : label}.
            {isLocal &&
              " The local inventory is used while neither FilaMan nor Spoolman is configured; a configured one always takes precedence."}
          </p>
        </>
      )}
    </section>
  )
}

/**
 * The spool's own low-stock threshold; placeholder shows the inherited one.
 * Saved on blur or Enter; empty returns to the material/default threshold.
 */
function SpoolThreshold({ spool }: { spool: Spool }) {
  const { can } = useAuth()
  const cache = useQueryClient()
  const { showErrorToast } = useCustomToast()
  const saved = spool.low_stock_g?.toString() ?? ""
  const [value, setValue] = useState(saved)
  const save = useMutation({
    mutationFn: (low_stock_g: number | null) =>
      SpoolInventoryService.inventorySetSpoolThreshold({
        path: { spool_id: spool.id },
        body: { low_stock_g },
      }),
    onSuccess: () => refreshSpools(cache),
    onError: (error: Error) => {
      setValue(saved)
      handleError.call(showErrorToast, error)
    },
  })
  const inherited =
    spool.threshold_g != null ? String(Math.round(spool.threshold_g)) : ""
  if (!can("printers:operate")) return <span>{saved || inherited || "—"}</span>
  const commit = () => {
    const next = value.trim()
    if (next === saved) return
    save.mutate(next === "" ? null : Number(next))
  }
  return (
    <Input
      aria-label={`Low-stock threshold of spool ${spool.id}`}
      className="h-8 w-24"
      type="number"
      min={0}
      step={10}
      placeholder={inherited}
      disabled={save.isPending}
      value={value}
      onChange={(event) => setValue(event.target.value)}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") commit()
      }}
    />
  )
}

/** Spool assignment of one tool; read-only without printers:operate. */
export function ToolSpool({
  printer,
  tool = 0,
}: {
  printer: Printer
  tool?: number
}) {
  const { can } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const status = useInventoryStatus()
  const spools = useSpools(!!status.data?.reachable)
  const saved = printerTool(printer, tool)
  // Assignments from a previously used inventory are shown but not offered.
  const sameProvider =
    !saved.spool_provider || saved.spool_provider === status.data?.provider
  const assigned = sameProvider ? (saved.spool_id ?? null) : null
  const [value, setValue] = useState(assigned ? String(assigned) : "")
  const save = useMutation({
    mutationFn: () =>
      PrintersService.setSpool({
        path: { printer_id: printer.id },
        body: { tool, spool_id: value ? Number(value) : null },
      }),
    onSuccess: () => {
      showSuccessToast(value ? "Spool assigned" : "Spool removed")
      void invalidate(cache, [
        allOf(printersListPrintersQueryKey),
        allOf(printersListLogQueryKey),
        ["printer-dashboard"],
      ])
    },
    onError: handleError.bind(showErrorToast),
  })
  if (!status.data?.enabled) return null
  const label = status.data.label ?? "inventory"
  const current = spools.data?.find((spool) => spool.id === assigned)
  const id = `tool-spool-${tool}`
  return (
    <div className="space-y-2">
      {!status.data.reachable && (
        <p className="text-sm text-muted-foreground">
          {label} is unreachable
          {status.data.error ? `: ${status.data.error}` : ""}.
        </p>
      )}
      {!sameProvider && saved.spool_id != null && (
        <p className="text-sm text-muted-foreground">
          Assigned{" "}
          {INVENTORY_LABELS[saved.spool_provider ?? ""] ?? saved.spool_provider}{" "}
          spool #{saved.spool_id} is not used while {label} is active.
        </p>
      )}
      {can("printers:operate") ? (
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault()
            save.mutate()
          }}
        >
          <div className="w-full max-w-md min-w-0 space-y-2">
            <Label htmlFor={id}>{label} spool</Label>
            <SearchableSelect
              id={id}
              value={value}
              disabled={!spools.data}
              onValueChange={setValue}
              options={[
                { value: "", label: "No spool" },
                ...(spools.data ?? []).map((spool) => ({
                  value: String(spool.id),
                  label: `${spool.title} #${spool.id}`,
                  description: spoolDetails(spool),
                  icon: <Swatch hex={spool.color_hex} />,
                  keywords: [spool.location ?? "", spool.color_hex ?? ""],
                })),
                ...(assigned && !current
                  ? [
                      {
                        value: String(assigned),
                        label: `#${assigned}`,
                        description: "Not in active spools",
                      },
                    ]
                  : []),
              ]}
              placeholder={spools.data ? "No spool" : "Loading spools…"}
              searchPlaceholder="Search spools by number, name, material, vendor…"
              emptyMessage="No matching spool."
            />
          </div>
          <LoadingButton
            type="submit"
            loading={save.isPending}
            disabled={value === (assigned ? String(assigned) : "")}
          >
            Save spool
          </LoadingButton>
        </form>
      ) : (
        <p className="text-sm">
          <span className="text-muted-foreground">{label} spool: </span>
          {current
            ? spoolLabel(current)
            : assigned
              ? `#${assigned}`
              : "No spool"}
        </p>
      )}
    </div>
  )
}

/**
 * Copy FilaMan custom field values (setting "FilaMan custom fields") into
 * empty FilaMan standard fields: preview, confirm, apply (superusers).
 */
function FillStandardFieldsButton({ disabled }: { disabled: boolean }) {
  const { user } = useAuth()
  const confirm = useConfirm()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const fill = useMutation({
    mutationFn: async () => {
      const planned =
        (await SpoolInventoryService.inventoryFillStandardFields()).data ?? []
      const count = planned.reduce(
        (sum, item) => sum + Object.keys(item.values).length,
        0,
      )
      if (!planned.length) return 0
      const ok = await confirm({
        title: "Fill FilaMan standard fields?",
        description: `${count} empty standard fields of ${planned.length} filaments get the value of their mapped custom field (${planned
          .slice(0, 3)
          .map((item) => item.name)
          .join(
            ", ",
          )}${planned.length > 3 ? ", …" : ""}). Existing values are kept.`,
        confirmLabel: "Fill fields",
      })
      if (!ok) return null
      await SpoolInventoryService.inventoryFillStandardFields({
        query: { apply: true },
      })
      return count
    },
    onSuccess: (count) => {
      if (count === null) return
      showSuccessToast(
        count
          ? `${count} standard fields filled in FilaMan`
          : "No empty standard fields with custom field values",
      )
      void cache.invalidateQueries({
        queryKey: filamentsReadFilamentProfilesQueryKey(),
      })
    },
    onError: handleError.bind(showErrorToast),
  })
  if (!user?.is_superuser) return null
  return (
    <LoadingButton
      size="sm"
      variant="outline"
      disabled={disabled}
      loading={fill.isPending}
      title="Copy mapped custom fields into empty FilaMan standard fields"
      onClick={() => fill.mutate()}
    >
      <Wand2 /> Fill from custom fields
    </LoadingButton>
  )
}
