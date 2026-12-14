import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Check, Pencil, Plus, Trash2, Wrench } from "lucide-react"
import { useEffect, useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import { MaintenanceService, type MaintenanceTaskPublic } from "@/client"
import {
  maintenanceListAssetLinkedMaintenanceOptions,
  maintenanceListAssetMaintenanceOptions,
  maintenanceListPrinterLinkedMaintenanceOptions,
  maintenanceListPrinterMaintenanceOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { IconButton } from "@/components/Common/IconButton"
import { QueryState } from "@/components/Common/QueryState"
import {
  DoneDialog,
  type MaintenanceSubject,
  STATUS,
  SubjectTaskList,
  TaskProgress,
  useRefreshMaintenance,
} from "@/components/Maintenance/shared"
import { TemplateActions } from "@/components/Maintenance/Templates"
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
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { formatTimestamp, handleError } from "@/utils"

/**
 * Tasks of the other side of a printer–asset link (the asset a printer is
 * recorded as, or the printer recorded as this asset). Hidden when there is
 * none or the user may not read the other side (the API returns nothing).
 */
function LinkedTasks({ subject }: { subject: MaintenanceSubject }) {
  const printerSide = useQuery({
    ...maintenanceListPrinterLinkedMaintenanceOptions({
      path: { printer_id: subject.id },
    }),
    enabled: subject.kind === "printer",
  })
  const assetSide = useQuery({
    ...maintenanceListAssetLinkedMaintenanceOptions({
      path: { asset_id: subject.id },
    }),
    enabled: subject.kind === "asset",
  })
  const linked = subject.kind === "printer" ? printerSide : assetSide
  if (!linked.data?.length) return null
  return (
    <section className="space-y-2" aria-label="Linked maintenance">
      <h3 className="text-sm font-medium">
        {subject.kind === "printer"
          ? "Tasks of the linked asset"
          : "Tasks of the linked printer"}
      </h3>
      <SubjectTaskList items={linked.data} />
    </section>
  )
}

/**
 * Recurring maintenance of a printer or an asset: due state, mark done
 * (`maintenance:perform`), add/edit/delete (`maintenance:manage`).
 */
export function MaintenanceTasks({ subject }: { subject: MaintenanceSubject }) {
  const { can } = useAuth()
  const canManage = can("maintenance:manage")
  const confirm = useConfirm()
  const refresh = useRefreshMaintenance()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [editing, setEditing] = useState<MaintenanceTaskPublic | "new" | null>(
    null,
  )
  const [completing, setCompleting] = useState<MaintenanceTaskPublic | null>(
    null,
  )
  // One of the two runs, depending on the subject.
  const printerTasks = useQuery({
    ...maintenanceListPrinterMaintenanceOptions({
      path: { printer_id: subject.id },
    }),
    enabled: subject.kind === "printer",
  })
  const assetTasks = useQuery({
    ...maintenanceListAssetMaintenanceOptions({
      path: { asset_id: subject.id },
    }),
    enabled: subject.kind === "asset",
  })
  const tasks = subject.kind === "printer" ? printerTasks : assetTasks
  const remove = useMutation({
    mutationFn: (task: MaintenanceTaskPublic) =>
      MaintenanceService.deleteMaintenanceTask({
        path: { task_id: task.id },
      }),
    onSuccess: () => {
      showSuccessToast("Maintenance task deleted")
      refresh()
    },
    onError: handleError.bind(showErrorToast),
  })

  return (
    <section className="space-y-4" aria-label="Maintenance">
      {canManage && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => setEditing("new")}>
            <Plus aria-hidden="true" /> Add task
          </Button>
          <TemplateActions subject={subject} tasks={tasks.data ?? []} />
        </div>
      )}
      <QueryState
        pending={tasks.isPending}
        error={tasks.isError}
        loadingMessage="Loading maintenance…"
        skeleton="table"
        errorMessage="Unable to load maintenance tasks."
        onRetry={() => void tasks.refetch()}
      />
      {tasks.data?.length === 0 && (
        <EmptyState
          compact
          icon={Wrench}
          title="No maintenance tasks."
          description={
            !canManage
              ? "Someone with maintenance:manage can add recurring tasks."
              : subject.kind === "printer"
                ? "Add recurring tasks, e.g. clean the nozzle every 200 print hours or check the belts every 90 days."
                : "Add recurring tasks, e.g. check the fan every 90 days or replace the filter every 180 days."
          }
        />
      )}
      {!!tasks.data?.length && (
        <ul className="divide-y rounded-md border">
          {tasks.data.map((task) => {
            const status = STATUS[task.status]
            return (
              <li key={task.id} className="space-y-2 p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{task.name}</span>
                  <Badge variant={status.variant}>{status.label}</Badge>
                  {task.hold_when_due && (
                    <Badge variant="outline">Holds printer</Badge>
                  )}
                  <div className="ml-auto flex flex-wrap items-center gap-1">
                    {can("maintenance:perform") && (
                      <Button
                        size="sm"
                        variant={task.status === "ok" ? "outline" : "default"}
                        onClick={() => setCompleting(task)}
                      >
                        <Check aria-hidden="true" /> Mark done
                      </Button>
                    )}
                    {canManage && (
                      <>
                        <IconButton
                          label={`Edit ${task.name}`}
                          onClick={() => setEditing(task)}
                        >
                          <Pencil aria-hidden="true" />
                        </IconButton>
                        <IconButton
                          label={`Delete ${task.name}`}
                          disabled={remove.isPending}
                          onClick={async () => {
                            if (
                              await confirm({
                                title: `Delete "${task.name}"?`,
                                description:
                                  subject.kind === "printer"
                                    ? "Earlier entries stay in the printer log."
                                    : "Earlier entries stay in the asset history.",
                                confirmLabel: "Delete",
                                destructive: true,
                              })
                            )
                              remove.mutate(task)
                          }}
                        >
                          <Trash2 aria-hidden="true" />
                        </IconButton>
                      </>
                    )}
                  </div>
                </div>
                <TaskProgress task={task} />
                {task.description && (
                  <p className="whitespace-pre-wrap break-words">
                    {task.description}
                  </p>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {editing && (
        <TaskEditor
          subject={subject}
          task={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
      {completing && (
        <DoneDialog
          subject={subject}
          task={completing}
          onClose={() => setCompleting(null)}
        />
      )}
      <LinkedTasks subject={subject} />
    </section>
  )
}

const today = () => {
  const now = new Date()
  const offset = now.getTimezoneOffset() * 60_000
  return new Date(now.getTime() - offset).toISOString().slice(0, 10)
}

// TextField type="number" registers with valueAsNumber (NaN when empty).
const taskSchema = (kind: MaintenanceSubject["kind"]) =>
  z
    .object({
      name: z.string().trim().min(1, "Enter a name.").max(128),
      description: z.string().max(2000),
      interval_hours: z.union([
        z.nan(),
        z
          .number()
          .positive("Use a positive number.")
          .max(100_000, "Use at most 100000 hours."),
      ]),
      interval_days: z.union([
        z.nan(),
        z
          .number()
          .int("Enter whole days.")
          .min(1, "Use at least 1 day.")
          .max(3650, "Use at most 3650 days."),
      ]),
      hold_when_due: z.boolean(),
      last_done: z
        .string()
        .refine((value) => !value || value <= today(), "Not in the future."),
    })
    .refine(
      (values) =>
        !Number.isNaN(values.interval_hours) ||
        !Number.isNaN(values.interval_days),
      kind === "printer"
        ? {
            path: ["interval_hours"],
            message: "Set print hours, days or both.",
          }
        : { path: ["interval_days"], message: "Enter the number of days." },
    )
type TaskValues = z.infer<ReturnType<typeof taskSchema>>

const orNull = (value: number) => (Number.isNaN(value) ? null : value)

function TaskEditor({
  subject,
  task,
  onClose,
}: {
  subject: MaintenanceSubject
  task: MaintenanceTaskPublic | null
  onClose: () => void
}) {
  const refresh = useRefreshMaintenance()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const form = useForm<TaskValues>({
    resolver: zodResolver(taskSchema(subject.kind)),
    defaultValues: {
      name: task?.name ?? "",
      description: task?.description ?? "",
      interval_hours: task?.interval_hours ?? Number.NaN,
      interval_days: task?.interval_days ?? Number.NaN,
      hold_when_due: task?.hold_when_due ?? false,
      last_done: "",
    },
    mode: "onTouched",
  })
  // The "set an interval" error sits on the hours field; re-check it when
  // only the days change.
  useEffect(() => {
    const subscription = form.watch((_values, { name }) => {
      if (
        name === "interval_days" &&
        form.getFieldState("interval_hours").error
      )
        void form.trigger("interval_hours")
    })
    return () => subscription.unsubscribe()
  }, [form])
  const { confirmDiscard } = useUnsavedChanges(
    () => form.formState.isDirty,
    "maintenance task",
  )
  const save = useMutation({
    mutationFn: (values: TaskValues) => {
      const body = {
        name: values.name,
        description: values.description,
        interval_hours: orNull(values.interval_hours),
        interval_days: orNull(values.interval_days),
        hold_when_due: values.hold_when_due,
        // Start of the chosen local day; empty keeps the current value.
        last_done_at: values.last_done
          ? new Date(`${values.last_done}T00:00`).toISOString()
          : null,
      }
      if (task)
        return MaintenanceService.updateMaintenanceTask({
          path: { task_id: task.id },
          body,
        })
      return subject.kind === "printer"
        ? MaintenanceService.createPrinterMaintenance({
            path: { printer_id: subject.id },
            body,
          })
        : MaintenanceService.createAssetMaintenance({
            path: { asset_id: subject.id },
            body,
          })
    },
    onSuccess: () => {
      showSuccessToast(task ? "Maintenance task saved" : "Task added")
      form.reset(form.getValues())
      refresh()
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const close = async () => {
    if (!save.isPending && (await confirmDiscard())) onClose()
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) void close()
      }}
    >
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {task ? "Edit maintenance task" : "New maintenance task"}
          </DialogTitle>
          <DialogDescription>
            {subject.kind === "printer"
              ? "Due after the print hours or the days since it was last done, whichever comes first."
              : "Due after the days since it was last done."}
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => save.mutate(values))}
        >
          <fieldset disabled={save.isPending} className="space-y-4">
            <TextField
              form={form}
              name="name"
              label="Name"
              maxLength={128}
              placeholder="Clean nozzle"
            />
            <div className="grid gap-4 sm:grid-cols-2">
              {subject.kind === "printer" && (
                <TextField
                  form={form}
                  name="interval_hours"
                  label="Every … print hours"
                  type="number"
                  min={0}
                  step="any"
                />
              )}
              <TextField
                form={form}
                name="interval_days"
                label="Every … days"
                type="number"
                min={1}
                step={1}
              />
            </div>
            <TextField
              form={form}
              name="last_done"
              label="Last done"
              type="date"
              max={today()}
              description={
                task
                  ? `Leave empty to keep ${formatTimestamp(task.last_done_at)}.`
                  : "Leave empty to start counting now."
              }
            />
            <TextField
              form={form}
              name="description"
              label="Instructions (optional)"
              multiline
              rows={3}
              maxLength={2000}
            />
            {subject.kind === "printer" && (
              <CheckboxField
                form={form}
                name="hold_when_due"
                label="Hold the printer when due"
                description="Automatic production dispatch skips the printer until the task is marked done."
              />
            )}
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={() => void close()}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={save.isPending}>
              {task ? "Save" : "Add task"}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
