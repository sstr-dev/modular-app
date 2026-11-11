import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Download, RefreshCw } from "lucide-react"
import { useState } from "react"
import { PrintersService, type Spool, SpoolmanService } from "@/client"
import {
  filamentsReadLibraryQueryKey,
  printersListLogQueryKey,
  printersListPrintersQueryKey,
  spoolmanReadSpoolsOptions,
  spoolmanReadStatusOptions,
} from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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
import { handleError } from "@/utils"
import { Swatch } from "./Filament"
import type { Printer } from "./PrinterDetails"

export function useSpoolmanStatus() {
  const { can } = useAuth()
  return useQuery({
    ...spoolmanReadStatusOptions(),
    enabled: can("printers:read"),
    staleTime: 60_000,
  })
}

function useSpools(enabled: boolean) {
  return useQuery({
    ...spoolmanReadSpoolsOptions(),
    enabled,
    staleTime: 30_000,
  })
}

const spoolLabel = (spool: Spool) =>
  [
    `#${spool.id} ${spool.name}`,
    spool.material,
    spool.vendor,
    spool.remaining_weight != null
      ? `${Math.round(spool.remaining_weight)} g left`
      : null,
  ]
    .filter(Boolean)
    .join(" · ")

/** Spoolman status, spool list and library import (filament library page). */
export function SpoolmanPanel() {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const status = useSpoolmanStatus()
  const ready = !!status.data?.reachable
  const spools = useSpools(ready)
  const importLibrary = useMutation({
    mutationFn: async () => (await SpoolmanService.importLibrary()).data,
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
    <section className="space-y-4" aria-label="Spoolman">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <h2 className="font-semibold">Spoolman</h2>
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
            errorMessage="Unable to load spools from Spoolman."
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
                  <TableHead>Location</TableHead>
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
                    </TableCell>
                    <TableCell>{spool.location ?? "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          <p className="text-xs text-muted-foreground">
            Assign a spool to a printer in its Material tab. Filament used by
            each recorded print is then deducted from that spool in Spoolman.
          </p>
        </>
      )}
    </section>
  )
}

/** Spool assignment on the printer page; read-only without printers:operate. */
export function PrinterSpool({
  printer,
  assigned,
}: {
  printer: Printer
  assigned: number | null
}) {
  const { can } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const status = useSpoolmanStatus()
  const spools = useSpools(!!status.data?.reachable)
  const [value, setValue] = useState(assigned ? String(assigned) : "")
  const save = useMutation({
    mutationFn: () =>
      PrintersService.setSpool({
        path: { printer_id: printer.id },
        body: { spool_id: value ? Number(value) : null },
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
  const current = spools.data?.find((spool) => spool.id === assigned)
  return (
    <section className="space-y-3" aria-label="Spoolman spool">
      <h3 className="font-medium">Spoolman spool</h3>
      <p className="text-sm text-muted-foreground">
        Filament used by recorded prints is deducted from this spool.
        {printer.provider === "moonraker" &&
          " Leave empty if Moonraker already reports usage to Spoolman itself."}
      </p>
      {!status.data.reachable && (
        <p className="text-sm text-muted-foreground">
          Spoolman is unreachable
          {status.data.error ? `: ${status.data.error}` : ""}.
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
          <div className="space-y-2">
            <Label htmlFor="printer-spool">Spool</Label>
            <NativeSelect
              id="printer-spool"
              value={value}
              disabled={!spools.data}
              onChange={(event) => setValue(event.target.value)}
            >
              <option value="">No spool</option>
              {spools.data?.map((spool) => (
                <option key={spool.id} value={spool.id}>
                  {spoolLabel(spool)}
                </option>
              ))}
              {assigned && !current && (
                <option value={assigned}>
                  #{assigned} (not in active spools)
                </option>
              )}
            </NativeSelect>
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
          {current
            ? spoolLabel(current)
            : assigned
              ? `#${assigned}`
              : "No spool"}
        </p>
      )}
    </section>
  )
}
