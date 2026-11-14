import { useMutation, useQueryClient } from "@tanstack/react-query"
import {
  Ban,
  CirclePause,
  CirclePlay,
  FileUp,
  Hand,
  Power,
  PowerOff,
  RotateCcw,
  SlidersHorizontal,
  Square,
} from "lucide-react"
import { useState } from "react"
import { PrintersService } from "@/client"
import {
  printersListLogQueryKey,
  printersListPrintersQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import type { Printer } from "@/components/Printers/Details/shared"
import {
  MOTION_PROVIDERS,
  PrinterControlsDialog,
} from "@/components/Printers/PrinterControls"
import { SendToPrinterDialog } from "@/components/Printers/SendToPrinterDialog"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { Textarea } from "@/components/ui/textarea"
import useCustomToast from "@/hooks/useCustomToast"
import { usePrinterEnergy } from "@/hooks/usePrinterEnergy"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

type Operation = "decommission" | "recommission" | "hold" | "release"
type Control = "pause" | "resume" | "cancel"

const operationText: Record<Operation, string> = {
  decommission: "Printer decommissioned",
  recommission: "Printer back in service",
  hold: "Printer held",
  release: "Printer released",
}

/** Operator actions for one printer; render only with printers:operate. */
export function PrinterActions({ printer }: { printer: Printer }) {
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [noteFor, setNoteFor] = useState<"decommission" | "hold" | null>(null)
  const [sending, setSending] = useState(false)
  const [controls, setControls] = useState(false)
  const refresh = () =>
    invalidate(cache, [
      ["printer-dashboard"],
      allOf(printersListLogQueryKey),
      allOf(printersListPrintersQueryKey),
    ])
  const operation = useMutation({
    mutationFn: ({ action, note }: { action: Operation; note?: string }) =>
      PrintersService.changeOperation({
        path: { printer_id: printer.id, action },
        body: note ? { note } : null,
      }),
    onSuccess: (_, { action }) => {
      setNoteFor(null)
      showSuccessToast(operationText[action])
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const control = useMutation({
    mutationFn: (action: Control) =>
      PrintersService.control({ path: { printer_id: printer.id, action } }),
    onSuccess: (_, action) => {
      showSuccessToast(
        { pause: "Pause sent", resume: "Resume sent", cancel: "Cancel sent" }[
          action
        ],
      )
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const energy = usePrinterEnergy().get(printer.id)
  const power = useMutation({
    mutationFn: (action: "on" | "off") =>
      PrintersService.switchPower({ path: { printer_id: printer.id, action } }),
    onSuccess: (_, action) => {
      showSuccessToast(action === "on" ? "Power on sent" : "Power off sent")
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const busy = operation.isPending || control.isPending || power.isPending
  const live = printer.connection === "online"
  const printing = ["printing", "paused"].includes(printer.state)

  return (
    <section className="flex flex-wrap gap-2" aria-label="Printer actions">
      {printer.is_active && !["printing", "paused"].includes(printer.state) && (
        <Button
          variant="outline"
          disabled={busy || !live}
          onClick={() => setSending(true)}
        >
          <FileUp /> Print file…
        </Button>
      )}
      {sending && (
        <SendToPrinterDialog open printer={printer} onOpenChange={setSending} />
      )}
      {printer.is_active && MOTION_PROVIDERS.has(printer.provider) && (
        <Button
          variant="outline"
          disabled={busy || !live}
          onClick={() => setControls(true)}
        >
          <SlidersHorizontal /> Controls…
        </Button>
      )}
      {controls && (
        <PrinterControlsDialog
          open
          printer={printer}
          onOpenChange={setControls}
          onDone={() => void refresh()}
        />
      )}
      {printer.state === "printing" && (
        <Button
          variant="outline"
          disabled={busy || !live}
          onClick={() => control.mutate("pause")}
        >
          <CirclePause /> Pause
        </Button>
      )}
      {printer.state === "paused" && (
        <Button
          variant="outline"
          disabled={busy || !live}
          onClick={() => control.mutate("resume")}
        >
          <CirclePlay /> Resume
        </Button>
      )}
      {["printing", "paused"].includes(printer.state) && (
        <Button
          variant="outline"
          disabled={busy || !live}
          onClick={async () => {
            if (
              await confirm({
                title: "Cancel print?",
                description: `The current print on ${printer.name} will be stopped. This cannot be undone.`,
                confirmLabel: "Cancel print",
                cancelLabel: "Keep printing",
                destructive: true,
              })
            )
              control.mutate("cancel")
          }}
        >
          <Square /> Cancel print
        </Button>
      )}
      {energy?.switchable &&
        (energy.switch_state === "on" ? (
          <Button
            variant="outline"
            disabled={busy || printing}
            title={
              printing
                ? "Not while printing; finish or cancel the print first"
                : undefined
            }
            onClick={async () => {
              if (
                await confirm({
                  title: `Switch off ${printer.name}?`,
                  description:
                    "Cuts power at the smart plug. Make sure the hotend has cooled down.",
                  confirmLabel: "Switch off",
                  destructive: true,
                })
              )
                power.mutate("off")
            }}
          >
            <PowerOff /> Power off
          </Button>
        ) : (
          // Offline printers are not queried: offer switching on.
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => power.mutate("on")}
          >
            <Power /> Power on
          </Button>
        ))}
      {printer.is_active && !printer.is_held && (
        <Button
          variant="outline"
          disabled={busy}
          onClick={() => setNoteFor("hold")}
        >
          <Hand /> Hold
        </Button>
      )}
      {printer.is_active && printer.is_held && (
        <Button
          variant="outline"
          disabled={busy}
          onClick={() => operation.mutate({ action: "release" })}
        >
          <CirclePlay /> Release
        </Button>
      )}
      {printer.is_active ? (
        <Button
          variant="outline"
          disabled={busy}
          onClick={() => setNoteFor("decommission")}
        >
          <PowerOff /> Decommission
        </Button>
      ) : (
        <Button
          variant="outline"
          disabled={busy}
          onClick={() => operation.mutate({ action: "recommission" })}
        >
          <RotateCcw /> Recommission
        </Button>
      )}
      <NoteDialog
        key={noteFor ?? "closed"}
        open={noteFor !== null}
        pending={operation.isPending}
        title={
          noteFor === "decommission"
            ? `Decommission ${printer.name}?`
            : `Hold ${printer.name}?`
        }
        description={
          noteFor === "decommission"
            ? "The printer is hidden from the overview until it is recommissioned. Live monitoring continues."
            : "Marks the printer as needing attention, e.g. to clear the bed or check a print."
        }
        confirmLabel={noteFor === "decommission" ? "Decommission" : "Hold"}
        icon={noteFor === "decommission" ? <Ban /> : <Hand />}
        onOpenChange={(open) => {
          if (!open) setNoteFor(null)
        }}
        onConfirm={(note) => {
          if (noteFor) operation.mutate({ action: noteFor, note })
        }}
      />
    </section>
  )
}

function NoteDialog({
  open,
  pending,
  title,
  description,
  confirmLabel,
  icon,
  onOpenChange,
  onConfirm,
}: {
  open: boolean
  pending: boolean
  title: string
  description: string
  confirmLabel: string
  icon: React.ReactNode
  onOpenChange: (open: boolean) => void
  onConfirm: (note: string) => void
}) {
  const [note, setNote] = useState("")
  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        if (!pending) onOpenChange(value)
      }}
    >
      <DialogContent className="sm:max-w-lg" showCloseButton={!pending}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            onConfirm(note.trim())
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="printer-operation-note">Reason (optional)</Label>
            <Textarea
              id="printer-operation-note"
              value={note}
              maxLength={2000}
              onChange={(event) => setNote(event.target.value)}
            />
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={pending}>
              {icon}
              {confirmLabel}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
