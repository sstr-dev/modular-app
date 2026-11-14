import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { RotateCcw, Scale, X } from "lucide-react"
import { useEffect, useState } from "react"
import { type PendingUsage, type Spool, SpoolInventoryService } from "@/client"
import {
  spoolInventoryReadPendingUsageOptions,
  spoolInventoryReadPendingUsageQueryKey,
  spoolInventoryReadSpoolsQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { ErrorNotice, WarningNotice } from "@/components/Common/Notice"
import { INVENTORY_LABELS } from "@/components/Printers/Inventory/SpoolInventory"
import { Button } from "@/components/ui/button"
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
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { formatTimestamp, getErrorDetail, handleError } from "@/utils"

const grams = (value: number | null | undefined) =>
  value == null ? "—" : `${Math.round(value * 10) / 10} g`

/** Weigh a spool: gross weight → preview (remaining before/after) → apply. */
export function WeighSpoolDialog({
  spool,
  label,
  onClose,
}: {
  spool: Spool
  label: string
  onClose: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [text, setText] = useState("")
  const [gross, setGross] = useState<number | null>(null)
  // Preview only after typing pauses.
  useEffect(() => {
    const value = Number(text.replace(",", "."))
    const timer = setTimeout(
      () => setGross(Number.isFinite(value) && value > 0 ? value : null),
      300,
    )
    return () => clearTimeout(timer)
  }, [text])
  const preview = useQuery({
    queryKey: ["spool-measurement-preview", spool.id, gross],
    queryFn: async () =>
      (
        await SpoolInventoryService.inventoryMeasureSpool({
          path: { spool_id: spool.id },
          body: { gross_weight_g: gross ?? 0 },
        })
      ).data,
    enabled: gross !== null,
    retry: false,
  })
  const apply = useMutation({
    mutationFn: async () =>
      (
        await SpoolInventoryService.inventoryMeasureSpool({
          path: { spool_id: spool.id },
          body: { gross_weight_g: gross ?? 0, apply: true },
        })
      ).data,
    onSuccess: (result) => {
      showSuccessToast(
        `Spool #${spool.id}: ${grams(result.spool?.remaining_weight ?? result.remaining_after_g)} remaining in ${label}`,
      )
      void invalidate(cache, [allOf(spoolInventoryReadSpoolsQueryKey)])
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const data = preview.data
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>
            Weigh spool #{spool.id} {spool.name}
          </DialogTitle>
          <DialogDescription>
            Put the whole spool on the scale and enter the gross weight. {label}{" "}
            subtracts the empty spool ({grams(spool.spool_weight)}) and stores
            the remaining filament.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <Label htmlFor="gross-weight">Gross weight (g)</Label>
          <Input
            id="gross-weight"
            inputMode="decimal"
            autoFocus
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="e.g. 1012"
          />
        </div>
        {preview.isError && (
          <ErrorNotice>
            {getErrorDetail(preview.error) ?? "Unable to calculate the weight."}
          </ErrorNotice>
        )}
        {data && (
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
            <dt className="text-muted-foreground">Remaining now</dt>
            <dd>{grams(data.remaining_before_g)}</dd>
            <dt className="text-muted-foreground">Remaining after</dt>
            <dd className="font-medium">{grams(data.remaining_after_g)}</dd>
          </dl>
        )}
        {data && data.tare_g == null && (
          <WarningNotice>
            The empty spool weight is unknown; set it in {label} first.
          </WarningNotice>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <LoadingButton
            loading={apply.isPending}
            disabled={!data || data.tare_g == null}
            onClick={() => apply.mutate()}
          >
            <Scale /> Save to {label}
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Icon button opening the weigh dialog (printers:operate). */
export function WeighSpoolButton({
  spool,
  label,
}: {
  spool: Spool
  label: string
}) {
  const { can } = useAuth()
  const [open, setOpen] = useState(false)
  if (!can("printers:operate")) return null
  return (
    <>
      <Button
        variant="ghost"
        size="icon"
        aria-label={`Weigh spool #${spool.id}`}
        title="Weigh spool"
        onClick={() => setOpen(true)}
      >
        <Scale />
      </Button>
      {open && (
        <WeighSpoolDialog
          spool={spool}
          label={label}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

function usageText(entry: PendingUsage) {
  return entry.used_g != null
    ? `${entry.used_g.toFixed(1)} g`
    : entry.used_mm != null
      ? `${(entry.used_mm / 1000).toFixed(2)} m`
      : "—"
}

/** Failed usage bookings: retry or dismiss (handled in the inventory). */
export function PendingUsagePanel() {
  const { can } = useAuth()
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const pending = useQuery({
    ...spoolInventoryReadPendingUsageOptions(),
    enabled: can("printers:read"),
    staleTime: 30_000,
  })
  const refresh = () =>
    invalidate(cache, [
      spoolInventoryReadPendingUsageQueryKey(),
      allOf(spoolInventoryReadSpoolsQueryKey),
    ])
  const retry = useMutation({
    mutationFn: async (entry: PendingUsage) =>
      SpoolInventoryService.inventoryRetryPendingUsage({
        path: { job_id: entry.job_id, tool: entry.tool },
      }),
    onSuccess: () => {
      showSuccessToast("Usage booked")
      void refresh()
    },
    onError: (error) => {
      showErrorToast(getErrorDetail(error) ?? "Unable to book the usage")
      void refresh()
    },
  })
  const dismiss = useMutation({
    mutationFn: async (entry: PendingUsage) =>
      SpoolInventoryService.inventoryDismissPendingUsage({
        path: { job_id: entry.job_id, tool: entry.tool },
      }),
    onSuccess: () => void refresh(),
    onError: handleError.bind(showErrorToast),
  })
  const items = pending.data ?? []
  if (!items.length) return null
  return (
    <div className="space-y-2">
      <WarningNotice title={`${items.length} usage bookings failed`}>
        Retry sends a booking once more. If the inventory already shows the
        usage (e.g. the answer was lost), dismiss it instead to avoid booking
        twice.
      </WarningNotice>
      <ul className="divide-y rounded-md border text-sm">
        {items.map((entry) => (
          <li
            key={`${entry.job_id}-${entry.tool}`}
            className="flex flex-wrap items-center justify-between gap-2 p-2"
          >
            <div className="min-w-0">
              <div className="break-words">
                {entry.filename} (T{entry.tool}) on {entry.printer_name} ·{" "}
                {usageText(entry)} →{" "}
                {INVENTORY_LABELS[entry.spool_provider ?? ""] ??
                  entry.spool_provider}{" "}
                #{entry.spool_id}
              </div>
              <div className="text-xs text-muted-foreground">
                {formatTimestamp(entry.finished_at)} · {entry.error}
              </div>
            </div>
            {can("printers:operate") && (
              <div className="flex gap-2">
                <LoadingButton
                  size="sm"
                  variant="outline"
                  loading={
                    retry.isPending &&
                    retry.variables?.job_id === entry.job_id &&
                    retry.variables?.tool === entry.tool
                  }
                  onClick={() => retry.mutate(entry)}
                >
                  <RotateCcw /> Retry
                </LoadingButton>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={async () => {
                    if (
                      await confirm({
                        title: "Dismiss this booking?",
                        description:
                          "It is no longer retried. Book it in the inventory yourself if needed.",
                        confirmLabel: "Dismiss",
                      })
                    )
                      dismiss.mutate(entry)
                  }}
                >
                  <X /> Dismiss
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
