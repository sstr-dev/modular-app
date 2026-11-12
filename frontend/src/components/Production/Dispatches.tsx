import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Check, ListChecks, Send, X } from "lucide-react"
import { useState } from "react"
import {
  type DispatchPublic,
  type PartPublic,
  PrintersService,
  ProductionService,
} from "@/client"
import { productionListDispatchesOptions } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { IconButton } from "@/components/Common/IconButton"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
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
import { formatTimestamp, handleError } from "@/utils"
import { dispatchStatuses, dispatchVariant, refreshProduction } from "./common"

const ACTIVE = ["sending", "printing", "awaiting_confirmation"]
const PAGE_SIZE = 10

/** Inline "N good" confirmation that releases the printer. */
function ConfirmForm({ dispatch }: { dispatch: DispatchPublic }) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [good, setGood] = useState(String(dispatch.parts_per_plate))
  const confirm = useMutation({
    mutationFn: () =>
      ProductionService.confirmDispatch({
        path: { dispatch_id: dispatch.id },
        body: { good_qty: Math.max(0, Number(good) || 0) },
      }),
    onSuccess: () => {
      showSuccessToast("Plate confirmed; printer released")
      void refreshProduction(cache)
    },
    onError: handleError.bind(showErrorToast),
  })
  const id = `confirm-${dispatch.id}`
  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        confirm.mutate()
      }}
    >
      <div className="space-y-1">
        <Label htmlFor={id} className="text-xs">
          Good parts (of {dispatch.parts_per_plate})
        </Label>
        <Input
          id={id}
          type="number"
          min={0}
          className="h-8 w-24"
          value={good}
          onChange={(event) => setGood(event.target.value)}
        />
      </div>
      <LoadingButton type="submit" size="sm" loading={confirm.isPending}>
        <Check /> Confirm
      </LoadingButton>
    </form>
  )
}

export function DispatchList({
  projectId,
  printerId,
  activeOnly = false,
  title,
}: {
  projectId?: string
  printerId?: string
  activeOnly?: boolean
  title: string
}) {
  const { can } = useAuth()
  const cache = useQueryClient()
  const ask = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const dispatches = useQuery({
    ...productionListDispatchesOptions({
      query: {
        ...(projectId ? { project_id: projectId } : {}),
        ...(printerId ? { printer_id: printerId } : {}),
        active: activeOnly,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
    }),
    refetchInterval: 15_000,
  })
  const cancel = useMutation({
    mutationFn: (id: string) =>
      ProductionService.cancelDispatch({ path: { dispatch_id: id } }),
    onSuccess: () => {
      showSuccessToast("Dispatch cancelled")
      void refreshProduction(cache)
    },
    onError: handleError.bind(showErrorToast),
  })
  if (activeOnly && dispatches.data?.count === 0) return null
  return (
    <section className="space-y-3" aria-label={title}>
      <h3 className="font-medium">{title}</h3>
      <QueryState
        pending={dispatches.isPending}
        error={dispatches.isError}
        loadingMessage="Loading prints…"
        errorMessage="Unable to load production prints."
        onRetry={() => void dispatches.refetch()}
      />
      {dispatches.data?.count === 0 && (
        <EmptyState
          compact
          icon={ListChecks}
          title="No plates dispatched yet."
        />
      )}
      <ul className="divide-y rounded-md border">
        {dispatches.data?.data.map((item) => (
          <li
            key={item.id}
            className="flex flex-wrap items-center justify-between gap-3 p-3 text-sm"
          >
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={dispatchVariant(item.status)}>
                  {dispatchStatuses[item.status] ?? item.status}
                </Badge>
                <span className="font-medium">{item.part_name}</span>
                {!projectId && (
                  <Link
                    to="/projects/$projectId"
                    params={{ projectId: item.project_id }}
                    className="text-muted-foreground hover:underline"
                  >
                    {item.project_name}
                  </Link>
                )}
                {!printerId && (
                  <Link
                    to="/printer-dashboard/$printerId"
                    params={{ printerId: item.printer_id }}
                    className="text-muted-foreground hover:underline"
                  >
                    on {item.printer_name}
                  </Link>
                )}
              </div>
              <p className="text-xs text-muted-foreground">
                {item.filename} · {formatTimestamp(item.created_at)}
                {item.automatic
                  ? " · automatic"
                  : item.actor
                    ? ` · ${item.actor}`
                    : ""}
                {item.good_qty != null
                  ? ` · ${item.good_qty}/${item.parts_per_plate} good`
                  : ""}
                {item.error ? ` · ${item.error}` : ""}
              </p>
            </div>
            {can("printers:operate") && ACTIVE.includes(item.status) && (
              <div className="flex items-end gap-2">
                <ConfirmForm dispatch={item} />
                <IconButton
                  label="Cancel dispatch"
                  disabled={cancel.isPending}
                  onClick={async () => {
                    if (
                      await ask({
                        title: "Cancel this dispatch?",
                        description:
                          "The plate is no longer counted. The printer is not stopped; use Cancel print for that.",
                        confirmLabel: "Cancel dispatch",
                        cancelLabel: "Keep",
                        destructive: true,
                      })
                    )
                      cancel.mutate(item.id)
                  }}
                >
                  <X />
                </IconButton>
              </div>
            )}
          </li>
        ))}
      </ul>
      {dispatches.data && (
        <Pager
          page={page}
          onPageChange={setPage}
          count={dispatches.data.count}
          pageSize={PAGE_SIZE}
          noun="plates"
          busy={dispatches.isFetching}
          hideWhenSinglePage
        />
      )}
    </section>
  )
}

/** Send one plate of a part to a chosen printer now. */
export function DispatchPartDialog({
  part,
  onClose,
}: {
  part: PartPublic
  onClose: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [printerId, setPrinterId] = useState("")
  const printers = useQuery({
    queryKey: ["production", "printers"],
    queryFn: async () =>
      (await PrintersService.readDashboard({ query: { limit: 100 } })).data,
  })
  const send = useMutation({
    mutationFn: () =>
      ProductionService.dispatchPart({
        path: { part_id: part.id },
        body: { printer_id: printerId },
      }),
    onSuccess: () => {
      showSuccessToast("Plate sent; printing starts shortly")
      void refreshProduction(cache)
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const available = printers.data?.data.filter(
    (printer) => printer.is_active && !printer.is_held,
  )
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !send.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-lg" showCloseButton={!send.isPending}>
        <DialogHeader>
          <DialogTitle>Print {part.name}</DialogTitle>
          <DialogDescription>
            The file matching the printer's model is sent and started. The
            printer is held when the print ends until you confirm the result.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (printerId) send.mutate()
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="dispatch-printer">Printer</Label>
            <SearchableSelect
              id="dispatch-printer"
              value={printerId}
              onValueChange={setPrinterId}
              options={(available ?? []).map((printer) => ({
                value: printer.id,
                label: printer.name,
                description: [printer.model, printer.group, printer.state]
                  .filter(Boolean)
                  .join(" · "),
              }))}
              placeholder="Choose a printer…"
              searchPlaceholder="Search printers by name, model, group, state…"
              emptyMessage="No matching printer."
            />
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={send.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={send.isPending}
              disabled={!printerId}
            >
              <Send /> Send and print
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
