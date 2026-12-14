import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Check } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import {
  type MaintenanceOverviewItem,
  MaintenanceService,
  type MaintenanceTaskPublic,
} from "@/client"
import {
  assetsListEventsQueryKey,
  maintenanceListAssetLinkedMaintenanceQueryKey,
  maintenanceListAssetMaintenanceQueryKey,
  maintenanceListMaintenanceOverviewQueryKey,
  maintenanceListPrinterLinkedMaintenanceQueryKey,
  maintenanceListPrinterMaintenanceQueryKey,
  printersListLogQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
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
import { LoadingButton } from "@/components/ui/loading-button"
import { Progress } from "@/components/ui/progress"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf } from "@/lib/queryKeys"
import { cn } from "@/lib/utils"
import { formatTimestamp, handleError } from "@/utils"

/** What the tasks belong to; print hours and holding apply to printers only. */
export type MaintenanceSubject =
  | { kind: "printer"; id: string; isHeld: boolean }
  | { kind: "asset"; id: string }

export const STATUS = {
  due: { label: "Due", variant: "danger" },
  soon: { label: "Due soon", variant: "warning" },
  ok: { label: "OK", variant: "success" },
} as const

const hours = (value: number) =>
  value.toLocaleString(undefined, { maximumFractionDigits: 1 })

export function usage(task: MaintenanceTaskPublic): string[] {
  const parts: string[] = []
  if (task.interval_hours != null)
    parts.push(
      `${hours(task.hours_used)} of ${hours(task.interval_hours)} print hours`,
    )
  if (task.interval_days != null)
    parts.push(
      `${Math.floor(task.days_elapsed)} of ${task.interval_days} days` +
        (task.due_at
          ? ` (until ${new Date(task.due_at).toLocaleDateString()})`
          : ""),
    )
  return parts
}

export function useRefreshMaintenance() {
  const cache = useQueryClient()
  return () => {
    for (const key of [
      maintenanceListPrinterMaintenanceQueryKey,
      maintenanceListAssetMaintenanceQueryKey,
      maintenanceListMaintenanceOverviewQueryKey,
      maintenanceListPrinterLinkedMaintenanceQueryKey,
      maintenanceListAssetLinkedMaintenanceQueryKey,
      printersListLogQueryKey,
      assetsListEventsQueryKey,
    ])
      void cache.invalidateQueries({ queryKey: allOf(key) })
  }
}

/** Progress bar and interval usage of a task. */
export function TaskProgress({ task }: { task: MaintenanceTaskPublic }) {
  return (
    <>
      <Progress
        value={Math.min(1, task.progress) * 100}
        aria-label={`${task.name}: ${Math.round(task.progress * 100)}% of the interval used`}
        className={cn(
          task.status === "due" && "[&>*]:bg-danger",
          task.status === "soon" && "[&>*]:bg-warning",
        )}
      />
      <p className="text-xs text-muted-foreground">
        {[
          ...usage(task),
          `last done ${formatTimestamp(task.last_done_at)}`,
        ].join(" · ")}
      </p>
    </>
  )
}

const doneSchema = z.object({
  note: z.string().max(2000),
  release: z.boolean(),
})
type DoneValues = z.infer<typeof doneSchema>

export function DoneDialog({
  subject,
  task,
  onClose,
}: {
  subject: MaintenanceSubject
  task: MaintenanceTaskPublic
  onClose: () => void
}) {
  const { can } = useAuth()
  // Releasing a held printer is a printer operation of its own.
  const offerRelease =
    subject.kind === "printer" && subject.isHeld && can("printers:operate")
  const refresh = useRefreshMaintenance()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const form = useForm<DoneValues>({
    resolver: zodResolver(doneSchema),
    defaultValues: { note: "", release: offerRelease },
  })
  const done = useMutation({
    mutationFn: (body: DoneValues) =>
      MaintenanceService.completeMaintenanceTask({
        path: { task_id: task.id },
        body: {
          note: body.note.trim(),
          release: offerRelease && body.release,
        },
      }),
    onSuccess: () => {
      showSuccessToast(`${task.name} marked done`)
      refresh()
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !done.isPending) onClose()
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Mark “{task.name}” done</DialogTitle>
          <DialogDescription>
            Starts the interval again from now and adds an entry to the{" "}
            {subject.kind === "printer" ? "printer log" : "asset history"}.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => done.mutate(values))}
        >
          <fieldset disabled={done.isPending} className="space-y-4">
            <TextField
              form={form}
              name="note"
              label="Note (optional)"
              multiline
              rows={3}
              maxLength={2000}
              placeholder={
                subject.kind === "printer"
                  ? "e.g. Nozzle replaced with 0.4 mm hardened steel"
                  : "e.g. Filter replaced"
              }
            />
            {offerRelease && (
              <CheckboxField
                form={form}
                name="release"
                label="Release the printer"
                description="The printer is held; release it so it can print again."
              />
            )}
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={done.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={done.isPending}>
              Mark done
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function subjectOf(item: MaintenanceOverviewItem): MaintenanceSubject {
  return item.subject_kind === "printer"
    ? {
        kind: "printer",
        id: item.printer_id ?? "",
        isHeld: item.printer_held === true,
      }
    : { kind: "asset", id: item.asset_id ?? "" }
}

function SubjectLink({ item }: { item: MaintenanceOverviewItem }) {
  const className = "font-medium underline-offset-4 hover:underline"
  return item.subject_kind === "printer" ? (
    <Link
      to="/printer-dashboard/$printerId"
      params={{ printerId: item.printer_id ?? "" }}
      search={{ tab: "maintenance" }}
      className={className}
    >
      {item.subject_name}
    </Link>
  ) : (
    <Link
      to="/assets/$assetId"
      params={{ assetId: item.asset_id ?? "" }}
      search={{ tab: "maintenance" }}
      className={className}
    >
      {item.subject_name}
    </Link>
  )
}

/**
 * Tasks of several printers or assets: subject link, status, progress and
 * Mark done (`maintenance:perform`). Editing stays on the subject's tab.
 */
export function SubjectTaskList({
  items,
}: {
  items: MaintenanceOverviewItem[]
}) {
  const { can } = useAuth()
  const [completing, setCompleting] = useState<MaintenanceOverviewItem | null>(
    null,
  )
  return (
    <>
      <ul className="divide-y rounded-md border">
        {items.map((task) => {
          const badge = STATUS[task.status]
          return (
            <li key={task.id} className="space-y-2 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <SubjectLink item={task} />
                <span className="text-muted-foreground">·</span>
                <span>{task.name}</span>
                <Badge variant={badge.variant}>{badge.label}</Badge>
                <Badge variant="outline">
                  {task.subject_kind === "printer" ? "Printer" : "Asset"}
                </Badge>
                {task.printer_held && <Badge variant="warning">Held</Badge>}
                {can("maintenance:perform") && (
                  <Button
                    size="sm"
                    className="ml-auto"
                    variant={task.status === "ok" ? "outline" : "default"}
                    onClick={() => setCompleting(task)}
                  >
                    <Check aria-hidden="true" /> Mark done
                  </Button>
                )}
              </div>
              <TaskProgress task={task} />
            </li>
          )
        })}
      </ul>
      {completing && (
        <DoneDialog
          subject={subjectOf(completing)}
          task={completing}
          onClose={() => setCompleting(null)}
        />
      )}
    </>
  )
}
