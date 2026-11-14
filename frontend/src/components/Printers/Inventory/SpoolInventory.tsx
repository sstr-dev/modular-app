import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Download, RefreshCw } from "lucide-react"
import { useState } from "react"
import { PrintersService, type Spool, SpoolInventoryService } from "@/client"
import {
  filamentsReadLibraryQueryKey,
  printersListLogQueryKey,
  printersListPrintersQueryKey,
  spoolInventoryReadSpoolsOptions,
  spoolInventoryReadStatusOptions,
} from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryState } from "@/components/Common/QueryState"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import type { Printer } from "@/components/Printers/Details/shared"
import {
  printerTool,
  Swatch,
  useFilamentProfiles,
} from "@/components/Printers/Filament/Filament"
import {
  PendingUsagePanel,
  WeighSpoolButton,
} from "@/components/Printers/Inventory/SpoolWeights"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

/** Display names of inventory providers stored with spool assignments. */
export const INVENTORY_LABELS: Record<string, string> = {
  spoolman: "Spoolman",
  filaman: "FilaMan",
}

/** Configured inventory (Spoolman or FilaMan) and whether it is reachable. */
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

/** "PLA · Prusament · 640 g left · Shelf A" */
export const spoolDetails = (spool: Spool) =>
  [
    spool.material,
    spool.vendor,
    spool.remaining_weight != null
      ? `${Math.round(spool.remaining_weight)} g left${spool.low_stock ? " (low)" : ""}`
      : null,
    spool.location,
  ]
    .filter(Boolean)
    .join(" · ")

const spoolLabel = (spool: Spool) =>
  [`#${spool.id} ${spool.name}`, spoolDetails(spool)]
    .filter(Boolean)
    .join(" · ")

/** Inventory status, spool list and library import (filament library page). */
export function SpoolInventoryPanel() {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const status = useInventoryStatus()
  const ready = !!status.data?.reachable
  const spools = useSpools(ready)
  const profiles = useFilamentProfiles()
  const profileNames = new Map(
    (profiles.data?.profiles ?? []).map((profile) => [
      profile.id,
      profile.name,
    ]),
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
          <Badge variant={ready ? "success" : "danger"}>
            {ready
              ? `Connected${status.data.version ? ` · ${status.data.version}` : ""}`
              : "Unreachable"}
          </Badge>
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
          <LoadingButton
            size="sm"
            disabled={!ready}
            loading={importLibrary.isPending}
            onClick={() => importLibrary.mutate()}
          >
            <Download /> Import materials and colors
          </LoadingButton>
        </div>
      </div>
      {!ready && status.data.error && (
        <p className="text-sm text-muted-foreground">{status.data.error}</p>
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
            <EmptyState compact icon={Download} title="No active spools." />
          )}
          {!!spools.data?.length && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Spool</TableHead>
                  <TableHead>Material</TableHead>
                  <TableHead>Vendor</TableHead>
                  <TableHead>Remaining</TableHead>
                  <TableHead title="Low-stock threshold in grams; empty uses the material or default value">
                    Low at (g)
                  </TableHead>
                  <TableHead>Location</TableHead>
                  <TableHead title="Synced filament profile of the spool's filament">
                    Profile
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {spools.data.map((spool) => (
                  <TableRow key={spool.id}>
                    <TableCell>
                      <span className="inline-flex items-center gap-2">
                        <Swatch hex={spool.color_hex} />#{spool.id} {spool.name}
                      </span>
                    </TableCell>
                    <TableCell>{spool.material ?? "—"}</TableCell>
                    <TableCell>{spool.vendor ?? "—"}</TableCell>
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
                      <WeighSpoolButton spool={spool} label={label} />
                    </TableCell>
                    <TableCell>
                      <SpoolThreshold spool={spool} />
                    </TableCell>
                    <TableCell>{spool.location ?? "—"}</TableCell>
                    <TableCell>
                      {profileNames.get(spool.profile_id ?? "") ?? (
                        <span
                          className="text-muted-foreground"
                          title="Sync the filament profiles to link this spool"
                        >
                          —
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          <PendingUsagePanel />
          <p className="text-xs text-muted-foreground">
            Assign spools to printer tools in the printer's Material tab.
            Filament used by each recorded print is then booked per tool to the
            assigned spool in {label}.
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
    onSuccess: () =>
      cache.invalidateQueries({
        queryKey: spoolInventoryReadSpoolsOptions().queryKey,
      }),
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
                  label: `#${spool.id} ${spool.name}`,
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
