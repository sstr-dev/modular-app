import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CheckCircle2, RotateCcw, Scale, X } from "lucide-react"
import { useEffect, useState } from "react"
import { type PendingUsage, type Spool, SpoolInventoryService } from "@/client"
import {
  spoolInventoryReadLocalSpoolsQueryKey,
  spoolInventoryReadPendingUsageOptions,
  spoolInventoryReadPendingUsageQueryKey,
  spoolInventoryReadSpoolsQueryKey,
  spoolInventoryReadStatusQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { ErrorNotice, WarningNotice } from "@/components/Common/Notice"
import { INVENTORY_LABELS } from "@/components/Printers/Inventory/SpoolInventory"
import { Badge } from "@/components/ui/badge"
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

const httpStatus = (error: unknown) =>
  (error as { response?: { status?: number } })?.response?.status

/** When the next automatic retry runs, or why it does not. */
function retryText(entry: PendingUsage) {
  if (entry.next_retry_at == null)
    return entry.uncertain
      ? "manual retry only (the inventory cannot confirm the last attempt)"
      : "manual retry only"
  const when = new Date(entry.next_retry_at)
  return when.getTime() <= Date.now()
    ? "retried automatically shortly"
    : `next automatic retry ${formatTimestamp(entry.next_retry_at)}`
}

/** Failed usage bookings: retried automatically; retry or dismiss by hand. */
export function PendingUsagePanel({
  showEmpty = false,
}: {
  showEmpty?: boolean
}) {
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
      spoolInventoryReadStatusQueryKey(),
      allOf(spoolInventoryReadSpoolsQueryKey),
      allOf(spoolInventoryReadLocalSpoolsQueryKey),
    ])
  const send = (entry: PendingUsage, force = false) =>
    SpoolInventoryService.inventoryRetryPendingUsage({
      path: { job_id: entry.job_id, tool: entry.tool },
      query: { force },
    })
  const retry = useMutation({
    mutationFn: async (entry: PendingUsage) => {
      try {
        await send(entry)
      } catch (error) {
        // The inventory cannot tell whether the last attempt arrived.
        if (!(entry.uncertain && httpStatus(error) === 409)) throw error
        const ok = await confirm({
          title: "Book again anyway?",
          description: `${getErrorDetail(error) ?? "The last attempt may have arrived."} Booking again may book this usage twice.`,
          confirmLabel: "Book anyway",
          destructive: true,
        })
        if (!ok) return false
        await send(entry, true)
      }
      return true
    },
    onSuccess: (booked) => {
      if (!booked) return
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
  if (!items.length)
    return showEmpty && pending.isSuccess ? (
      <EmptyState
        compact
        icon={CheckCircle2}
        title="All usage is booked"
        description="Failed bookings appear here and are retried automatically."
      />
    ) : null
  return (
    <div className="space-y-2">
      <WarningNotice
        title={`${items.length} usage booking${items.length === 1 ? "" : "s"} pending`}
      >
        Failed bookings are retried automatically with growing pauses (up to 7
        days after the print). Before sending again, the app checks whether
        FilaMan already has the booking; Spoolman cannot tell, so an attempt
        that may have arrived needs a manual retry. Dismiss entries you booked
        yourself.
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
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                {entry.uncertain && (
                  <Badge variant="warning">may have arrived</Badge>
                )}
                <span>
                  {entry.attempts} attempt{entry.attempts === 1 ? "" : "s"} ·{" "}
                  {retryText(entry)}
                </span>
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
