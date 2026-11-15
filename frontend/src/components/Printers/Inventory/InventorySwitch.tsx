import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowRight, CheckCircle2 } from "lucide-react"
import { useEffect, useState } from "react"
import { SpoolInventoryService, type SpoolReference } from "@/client"
import {
  printersListLogQueryKey,
  printersListPrintersQueryKey,
  spoolInventoryReadReferencesOptions,
  spoolInventoryReadReferencesQueryKey,
  spoolInventoryReadStatusQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryState } from "@/components/Common/QueryState"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import { Swatch } from "@/components/Printers/Filament/Filament"
import { refreshSpools } from "@/components/Printers/Inventory/LocalSpools"
import {
  spoolDetails,
  useInventoryStatus,
  useSpools,
} from "@/components/Printers/Inventory/SpoolInventory"
import { Checkbox } from "@/components/ui/checkbox"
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

const keyOf = (ref: SpoolReference) => `${ref.provider}:${ref.spool_id}`
// Select values: "" = leave as is, "clear" = remove, else a spool id.
const CLEAR = "clear"

/**
 * Spools of another inventory still assigned to printer tools or NFC tags,
 * e.g. local spools after FilaMan was configured. Each is moved explicitly
 * to a spool of the active inventory or cleared.
 */
export function InventorySwitch() {
  const { can } = useAuth()
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const status = useInventoryStatus()
  const refs = useQuery({
    ...spoolInventoryReadReferencesOptions(),
    enabled: can("printers:read"),
  })
  const spools = useSpools(!!status.data?.reachable)
  const [targets, setTargets] = useState<Record<string, string>>({})
  const [archiveLocal, setArchiveLocal] = useState(true)
  // Start with the suggestions.
  useEffect(() => {
    if (!refs.data) return
    setTargets(
      Object.fromEntries(
        refs.data.map((ref) => [
          keyOf(ref),
          ref.suggestion != null ? String(ref.suggestion) : "",
        ]),
      ),
    )
  }, [refs.data])
  const label = status.data?.label ?? "the active inventory"
  const chosen = (refs.data ?? []).filter((ref) => targets[keyOf(ref)])
  const apply = useMutation({
    mutationFn: async () => {
      const clearing = chosen.filter((ref) => targets[keyOf(ref)] === CLEAR)
      const ok = await confirm({
        title: `Move ${chosen.length} spool assignment(s) to ${label}?`,
        description: `Printer tools, NFC tags and thresholds follow the chosen spools${clearing.length ? `; ${clearing.length} are removed` : ""}. Nothing is booked.`,
        confirmLabel: "Move",
      })
      if (!ok) return null
      return (
        await SpoolInventoryService.inventoryRemapReferences({
          body: {
            items: chosen.map((ref) => ({
              provider: ref.provider,
              spool_id: ref.spool_id,
              target_spool_id:
                targets[keyOf(ref)] === CLEAR
                  ? null
                  : Number(targets[keyOf(ref)]),
            })),
            archive_local: archiveLocal,
          },
        })
      ).data
    },
    onSuccess: (result) => {
      if (!result) return
      showSuccessToast(
        `Moved ${result.tools} tools, ${result.tags} tags, ${result.thresholds} thresholds${result.archived ? `; ${result.archived} local spools archived` : ""}`,
      )
      void invalidate(cache, [
        spoolInventoryReadReferencesQueryKey(),
        spoolInventoryReadStatusQueryKey(),
        allOf(printersListPrintersQueryKey),
        allOf(printersListLogQueryKey),
        ["printer-dashboard"],
      ])
      void refreshSpools(cache)
    },
    onError: handleError.bind(showErrorToast),
  })
  const options = [
    { value: "", label: "Leave as is" },
    { value: CLEAR, label: "Remove the assignment" },
    ...(spools.data ?? []).map((spool) => ({
      value: String(spool.id),
      label: `#${spool.id} ${spool.name}`,
      description: spoolDetails(spool),
      icon: <Swatch hex={spool.color_hex} />,
    })),
  ]
  const hasLocal = (refs.data ?? []).some((ref) => ref.provider === "local")
  return (
    <section className="space-y-4" aria-label="Switch inventory">
      <p className="text-sm text-muted-foreground">
        A configured FilaMan or Spoolman always takes precedence over the local
        inventory. After switching, printer tools and NFC tags may still point
        to spools of the previous inventory; they are not used until you move
        them to a spool of {label} here. Suggestions match the name, or the
        material and color.
      </p>
      <QueryState
        pending={refs.isPending}
        error={refs.isError}
        loadingMessage="Loading assignments…"
        errorMessage="Unable to load the assignments."
        onRetry={() => void refs.refetch()}
      />
      {refs.data?.length === 0 && (
        <EmptyState
          compact
          icon={CheckCircle2}
          title={`All assignments use ${label}`}
        />
      )}
      {!!refs.data?.length && (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Previous spool</TableHead>
                <TableHead>Used by</TableHead>
                <TableHead>
                  <span className="sr-only">to</span>
                </TableHead>
                <TableHead>Spool in {label}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {refs.data.map((ref) => (
                <TableRow key={keyOf(ref)}>
                  <TableCell>
                    <span className="inline-flex items-center gap-2">
                      <Swatch hex={ref.color_hex ?? null} />
                      {ref.provider_label} #{ref.spool_id}
                      {ref.name ? ` ${ref.name}` : ""}
                    </span>
                    {ref.material && (
                      <div className="text-xs text-muted-foreground">
                        {ref.material}
                      </div>
                    )}
                  </TableCell>
                  <TableCell className="text-sm">
                    {ref.tools.map((tool) => (
                      <div key={`${tool.printer_id}-${tool.tool}`}>
                        {tool.printer_name} T{tool.tool}
                      </div>
                    ))}
                    {ref.tags.length > 0 && (
                      <div className="text-muted-foreground">
                        {ref.tags.length} NFC tag
                        {ref.tags.length === 1 ? "" : "s"}
                      </div>
                    )}
                    {ref.threshold_g != null && (
                      <div className="text-muted-foreground">
                        low at {Math.round(ref.threshold_g)} g
                      </div>
                    )}
                  </TableCell>
                  <TableCell>
                    <ArrowRight
                      className="size-4 text-muted-foreground"
                      aria-hidden
                    />
                  </TableCell>
                  <TableCell className="min-w-64">
                    <SearchableSelect
                      aria-label={`Spool for ${ref.provider_label} #${ref.spool_id}`}
                      value={targets[keyOf(ref)] ?? ""}
                      onValueChange={(value) =>
                        setTargets({ ...targets, [keyOf(ref)]: value })
                      }
                      disabled={!can("printers:operate") || !spools.data}
                      options={options}
                      placeholder="Leave as is"
                      searchPlaceholder="Search spools…"
                      emptyMessage="No matching spool."
                    />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {can("printers:operate") && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              {hasLocal && status.data?.provider !== "local" ? (
                <div className="flex items-center gap-2">
                  <Checkbox
                    id="switch-archive-local"
                    checked={archiveLocal}
                    onCheckedChange={(checked) =>
                      setArchiveLocal(checked === true)
                    }
                  />
                  <Label htmlFor="switch-archive-local" className="font-normal">
                    Archive moved local spools
                  </Label>
                </div>
              ) : (
                <span />
              )}
              <LoadingButton
                loading={apply.isPending}
                disabled={!chosen.length}
                onClick={() => apply.mutate()}
              >
                Move {chosen.length} assignment{chosen.length === 1 ? "" : "s"}
              </LoadingButton>
            </div>
          )}
        </>
      )}
    </section>
  )
}
