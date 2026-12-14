import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ClipboardList, Copy, Pencil, Play, Trash2 } from "lucide-react"
import { useId, useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import {
  type MaintenanceApplyResult,
  MaintenanceService,
  type MaintenanceTaskPublic,
  type MaintenanceTaskSpec_Input,
  type MaintenanceTemplatePublic,
} from "@/client"
import {
  assetsListAssetsOptions,
  maintenanceListMaintenanceTemplatesOptions,
  maintenanceListMaintenanceTemplatesQueryKey,
  printersListPrintersOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { TextField } from "@/components/Common/FormFields"
import { IconButton } from "@/components/Common/IconButton"
import { MultiSearchableSelect } from "@/components/Common/MultiSearchableSelect"
import { QueryState } from "@/components/Common/QueryState"
import type { SearchableOption } from "@/components/Common/SearchableSelect"
import {
  type MaintenanceSubject,
  useRefreshMaintenance,
} from "@/components/Maintenance/shared"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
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
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf } from "@/lib/queryKeys"
import { handleError } from "@/utils"

type Kind = MaintenanceSubject["kind"]
type Spec = MaintenanceTaskSpec_Input

const KIND_LABEL = { printer: "printers", asset: "assets" } as const

/** Printers or assets to choose as targets (first 100 / 200 by name). */
function useTargetOptions(kind: Kind, exclude?: string): SearchableOption[] {
  const { can } = useAuth()
  const printers = useQuery({
    ...printersListPrintersOptions({ query: { limit: 100 } }),
    enabled: kind === "printer" && can("printers:read"),
  })
  const assets = useQuery({
    ...assetsListAssetsOptions({ query: { limit: 200, sort: "name" } }),
    enabled: kind === "asset" && can("assets:read"),
  })
  const options: SearchableOption[] =
    kind === "printer"
      ? (printers.data?.data ?? []).map((item) => ({
          value: item.id,
          label: item.name,
        }))
      : (assets.data?.data ?? []).map((item) => ({
          value: item.id,
          label: item.name,
          description: item.type_name,
        }))
  return options.filter((option) => option.value !== exclude)
}

function TargetPicker({
  kind,
  values,
  onChange,
  exclude,
  disabled,
}: {
  kind: Kind
  values: string[]
  onChange: (values: string[]) => void
  exclude?: string
  disabled?: boolean
}) {
  const id = useId()
  const options = useTargetOptions(kind, exclude)
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>
        {kind === "printer" ? "Target printers" : "Target assets"}
      </Label>
      <MultiSearchableSelect
        id={id}
        values={values}
        onValuesChange={onChange}
        options={options}
        disabled={disabled}
        placeholder={`Select ${KIND_LABEL[kind]}…`}
        searchPlaceholder={`Search ${KIND_LABEL[kind]}…`}
        emptyMessage={`No ${KIND_LABEL[kind]} found.`}
      />
    </div>
  )
}

/** Checkbox per task; all selected at first. */
function TaskChecklist({
  tasks,
  selected,
  onChange,
  disabled,
}: {
  tasks: MaintenanceTaskPublic[]
  selected: string[]
  onChange: (ids: string[]) => void
  disabled?: boolean
}) {
  const id = useId()
  return (
    <fieldset className="space-y-2" disabled={disabled}>
      <legend className="mb-2 text-sm font-medium">Tasks</legend>
      <div className="max-h-56 space-y-2 overflow-y-auto rounded-md border p-3">
        {tasks.map((task) => (
          <div key={task.id} className="flex items-center gap-2">
            <Checkbox
              id={`${id}-${task.id}`}
              checked={selected.includes(task.id)}
              onCheckedChange={(checked) =>
                onChange(
                  checked === true
                    ? [...selected, task.id]
                    : selected.filter((item) => item !== task.id),
                )
              }
            />
            <Label htmlFor={`${id}-${task.id}`} className="font-normal">
              {task.name}{" "}
              <span className="text-muted-foreground">({interval(task)})</span>
            </Label>
          </div>
        ))}
      </div>
    </fieldset>
  )
}

/** "every 200 print hours or 90 days" */
export function interval(task: {
  interval_hours?: number | null
  interval_days?: number | null
}): string {
  const parts = []
  if (task.interval_hours != null)
    parts.push(`${task.interval_hours} print hours`)
  if (task.interval_days != null) parts.push(`${task.interval_days} days`)
  return `every ${parts.join(" or ")}`
}

const specOf = (task: MaintenanceTaskPublic): Spec => ({
  name: task.name,
  description: task.description,
  interval_hours: task.interval_hours,
  interval_days: task.interval_days,
  hold_when_due: task.hold_when_due,
})

function useApplied(kind: Kind) {
  const { showSuccessToast } = useCustomToast()
  const refresh = useRefreshMaintenance()
  return (result: MaintenanceApplyResult) => {
    const noun = kind === "printer" ? "printer" : "asset"
    showSuccessToast(
      `${result.created} task${result.created === 1 ? "" : "s"} added to ` +
        `${result.targets} ${noun}${result.targets === 1 ? "" : "s"}` +
        (result.skipped
          ? `; ${result.skipped} skipped (same name already there)`
          : ""),
    )
    refresh()
  }
}

/** Copy some of a subject's tasks to other printers or assets. */
export function CopyTasksDialog({
  subject,
  tasks,
  onClose,
}: {
  subject: MaintenanceSubject
  tasks: MaintenanceTaskPublic[]
  onClose: () => void
}) {
  const { can } = useAuth()
  const { showErrorToast } = useCustomToast()
  const [selected, setSelected] = useState(tasks.map((task) => task.id))
  const [kind, setKind] = useState<Kind>(subject.kind)
  const [targets, setTargets] = useState<string[]>([])
  const applied = useApplied(kind)
  const canAssets = can("assets:read")
  const canPrinters = can("printers:read") && can("printers:details")
  const copy = useMutation({
    mutationFn: () =>
      MaintenanceService.copyMaintenanceTasks({
        body: { task_ids: selected, targets: { kind, ids: targets } },
      }),
    onSuccess: ({ data }) => {
      applied(data)
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !copy.isPending) onClose()
      }}
    >
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Copy tasks</DialogTitle>
          <DialogDescription>
            Adds the tasks to the targets, counting from now. A target that
            already has a task of the same name keeps its own.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <TaskChecklist
            tasks={tasks}
            selected={selected}
            onChange={setSelected}
            disabled={copy.isPending}
          />
          {canAssets && canPrinters && (
            <div className="space-y-2">
              <Label htmlFor="copy-kind">Copy to</Label>
              <NativeSelect
                id="copy-kind"
                value={kind}
                disabled={copy.isPending}
                onChange={(event) => {
                  setKind(event.target.value as Kind)
                  setTargets([])
                }}
              >
                <option value="printer">Printers</option>
                <option value="asset">Assets (days only)</option>
              </NativeSelect>
            </div>
          )}
          <TargetPicker
            kind={kind}
            values={targets}
            onChange={setTargets}
            exclude={subject.id}
            disabled={copy.isPending}
          />
        </div>
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            disabled={copy.isPending}
            onClick={onClose}
          >
            Cancel
          </Button>
          <LoadingButton
            loading={copy.isPending}
            disabled={!selected.length || !targets.length}
            onClick={() => copy.mutate()}
          >
            Copy
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const nameSchema = z.object({
  name: z.string().trim().min(1, "Enter a name.").max(128),
})

function useInvalidateTemplates() {
  const cache = useQueryClient()
  return () =>
    void cache.invalidateQueries({
      queryKey: allOf(maintenanceListMaintenanceTemplatesQueryKey),
    })
}

/** Save some of a subject's tasks as a template (or replace one). */
export function SaveTemplateDialog({
  subject,
  tasks,
  onClose,
}: {
  subject: MaintenanceSubject
  tasks: MaintenanceTaskPublic[]
  onClose: () => void
}) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const invalidate = useInvalidateTemplates()
  const [selected, setSelected] = useState(tasks.map((task) => task.id))
  const templates = useQuery(
    maintenanceListMaintenanceTemplatesOptions({
      query: { kind: subject.kind },
    }),
  )
  const form = useForm<z.infer<typeof nameSchema>>({
    resolver: zodResolver(nameSchema),
    defaultValues: { name: "" },
    mode: "onTouched",
  })
  const name = form.watch("name").trim().toLowerCase()
  const existing = templates.data?.find(
    (item) => item.name.toLowerCase() === name,
  )
  const save = useMutation({
    mutationFn: (values: z.infer<typeof nameSchema>) => {
      const body = {
        kind: subject.kind,
        name: values.name,
        tasks: tasks.filter((task) => selected.includes(task.id)).map(specOf),
      }
      return existing
        ? MaintenanceService.updateMaintenanceTemplate({
            path: { template_id: existing.id },
            body,
          })
        : MaintenanceService.createMaintenanceTemplate({ body })
    },
    onSuccess: () => {
      showSuccessToast(existing ? "Template replaced" : "Template saved")
      invalidate()
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !save.isPending) onClose()
      }}
    >
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Save as template</DialogTitle>
          <DialogDescription>
            A template for {KIND_LABEL[subject.kind]} keeps the tasks without
            dates; apply it to other {KIND_LABEL[subject.kind]} later.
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
              label="Template name"
              maxLength={128}
              placeholder="e.g. Core One"
              description={
                existing
                  ? "A template with this name exists; saving replaces its tasks."
                  : undefined
              }
            />
            <TaskChecklist
              tasks={tasks}
              selected={selected}
              onChange={setSelected}
            />
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={save.isPending}
              disabled={!selected.length}
            >
              {existing ? "Replace template" : "Save template"}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/**
 * Apply a template: from a subject's tab (template chosen here, target
 * fixed) or from the template list (template fixed, targets chosen here).
 */
export function ApplyTemplateDialog({
  kind,
  template: fixedTemplate,
  subjectId,
  onClose,
}: {
  kind: Kind
  template?: MaintenanceTemplatePublic
  subjectId?: string
  onClose: () => void
}) {
  const { showErrorToast } = useCustomToast()
  const applied = useApplied(kind)
  const templates = useQuery({
    ...maintenanceListMaintenanceTemplatesOptions({ query: { kind } }),
    enabled: !fixedTemplate,
  })
  const [templateId, setTemplateId] = useState(fixedTemplate?.id ?? "")
  const [targets, setTargets] = useState<string[]>(subjectId ? [subjectId] : [])
  const template =
    fixedTemplate ?? templates.data?.find((item) => item.id === templateId)
  const apply = useMutation({
    mutationFn: () =>
      MaintenanceService.applyMaintenanceTemplate({
        path: { template_id: templateId },
        body: { ids: targets },
      }),
    onSuccess: ({ data }) => {
      applied(data)
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !apply.isPending) onClose()
      }}
    >
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {fixedTemplate ? `Apply “${fixedTemplate.name}”` : "Apply template"}
          </DialogTitle>
          <DialogDescription>
            Adds the template's tasks, counting from now. Tasks whose name is
            already there are skipped.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {!fixedTemplate && (
            <div className="space-y-2">
              <Label htmlFor="apply-template">Template</Label>
              <NativeSelect
                id="apply-template"
                value={templateId}
                disabled={apply.isPending}
                onChange={(event) => setTemplateId(event.target.value)}
              >
                <option value="">Select a template…</option>
                {templates.data?.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </NativeSelect>
              {templates.data?.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  No templates for {KIND_LABEL[kind]} yet. Save one from the
                  tasks of a {kind}.
                </p>
              )}
            </div>
          )}
          {template && (
            <ul className="list-inside list-disc text-sm text-muted-foreground">
              {template.tasks.map((task) => (
                <li key={task.name}>
                  {task.name} ({interval(task)})
                </li>
              ))}
            </ul>
          )}
          {!subjectId && (
            <TargetPicker
              kind={kind}
              values={targets}
              onChange={setTargets}
              disabled={apply.isPending}
            />
          )}
        </div>
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            disabled={apply.isPending}
            onClick={onClose}
          >
            Cancel
          </Button>
          <LoadingButton
            loading={apply.isPending}
            disabled={!templateId || !targets.length}
            onClick={() => apply.mutate()}
          >
            Apply
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function RenameDialog({
  template,
  onClose,
}: {
  template: MaintenanceTemplatePublic
  onClose: () => void
}) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const invalidate = useInvalidateTemplates()
  const form = useForm<z.infer<typeof nameSchema>>({
    resolver: zodResolver(nameSchema),
    defaultValues: { name: template.name },
  })
  const rename = useMutation({
    mutationFn: (values: z.infer<typeof nameSchema>) =>
      MaintenanceService.updateMaintenanceTemplate({
        path: { template_id: template.id },
        body: { kind: template.kind, name: values.name, tasks: template.tasks },
      }),
    onSuccess: () => {
      showSuccessToast("Template renamed")
      invalidate()
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !rename.isPending) onClose()
      }}
    >
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Rename template</DialogTitle>
          <DialogDescription>
            To change its tasks, apply it to a {template.kind}, adjust the tasks
            there and save them under the same name.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => rename.mutate(values))}
        >
          <fieldset disabled={rename.isPending}>
            <TextField form={form} name="name" label="Name" maxLength={128} />
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={rename.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={rename.isPending}>
              Save
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** All templates with apply, rename and delete (`maintenance:manage`). */
export function TemplateList() {
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const invalidate = useInvalidateTemplates()
  const [applying, setApplying] = useState<MaintenanceTemplatePublic | null>(
    null,
  )
  const [renaming, setRenaming] = useState<MaintenanceTemplatePublic | null>(
    null,
  )
  const templates = useQuery(maintenanceListMaintenanceTemplatesOptions())
  const remove = useMutation({
    mutationFn: (template: MaintenanceTemplatePublic) =>
      MaintenanceService.deleteMaintenanceTemplate({
        path: { template_id: template.id },
      }),
    onSuccess: () => {
      showSuccessToast("Template deleted")
      invalidate()
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <section className="space-y-4" aria-label="Maintenance templates">
      <QueryState
        pending={templates.isPending}
        error={templates.isError}
        loadingMessage="Loading templates…"
        skeleton="table"
        errorMessage="Unable to load maintenance templates."
        onRetry={() => void templates.refetch()}
      />
      {templates.data?.length === 0 && (
        <EmptyState
          compact
          icon={ClipboardList}
          title="No templates."
          description="Save the tasks of a printer or an asset as a template on its Maintenance tab, then apply it to others here."
        />
      )}
      {!!templates.data?.length && (
        <ul className="divide-y rounded-md border">
          {templates.data.map((template) => (
            <li key={template.id} className="space-y-1 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{template.name}</span>
                <Badge variant="outline">
                  {template.kind === "printer" ? "Printers" : "Assets"}
                </Badge>
                <div className="ml-auto flex flex-wrap items-center gap-1">
                  <Button size="sm" onClick={() => setApplying(template)}>
                    <Play aria-hidden="true" /> Apply…
                  </Button>
                  <IconButton
                    label={`Rename ${template.name}`}
                    onClick={() => setRenaming(template)}
                  >
                    <Pencil aria-hidden="true" />
                  </IconButton>
                  <IconButton
                    label={`Delete ${template.name}`}
                    disabled={remove.isPending}
                    onClick={async () => {
                      if (
                        await confirm({
                          title: `Delete "${template.name}"?`,
                          description: "Tasks added from it stay.",
                          confirmLabel: "Delete",
                          destructive: true,
                        })
                      )
                        remove.mutate(template)
                    }}
                  >
                    <Trash2 aria-hidden="true" />
                  </IconButton>
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                {template.tasks
                  .map((task) => `${task.name} (${interval(task)})`)
                  .join(" · ")}
              </p>
            </li>
          ))}
        </ul>
      )}
      {applying && (
        <ApplyTemplateDialog
          kind={applying.kind}
          template={applying}
          onClose={() => setApplying(null)}
        />
      )}
      {renaming && (
        <RenameDialog template={renaming} onClose={() => setRenaming(null)} />
      )}
    </section>
  )
}

/** Copy / save as template / apply template, for a subject's tab. */
export function TemplateActions({
  subject,
  tasks,
}: {
  subject: MaintenanceSubject
  tasks: MaintenanceTaskPublic[]
}) {
  const [open, setOpen] = useState<"copy" | "save" | "apply" | null>(null)
  return (
    <>
      {tasks.length > 0 && (
        <>
          <Button size="sm" variant="outline" onClick={() => setOpen("copy")}>
            <Copy aria-hidden="true" /> Copy to…
          </Button>
          <Button size="sm" variant="outline" onClick={() => setOpen("save")}>
            <ClipboardList aria-hidden="true" /> Save as template
          </Button>
        </>
      )}
      <Button size="sm" variant="outline" onClick={() => setOpen("apply")}>
        <Play aria-hidden="true" /> Apply template
      </Button>
      {open === "copy" && (
        <CopyTasksDialog
          subject={subject}
          tasks={tasks}
          onClose={() => setOpen(null)}
        />
      )}
      {open === "save" && (
        <SaveTemplateDialog
          subject={subject}
          tasks={tasks}
          onClose={() => setOpen(null)}
        />
      )}
      {open === "apply" && (
        <ApplyTemplateDialog
          kind={subject.kind}
          subjectId={subject.id}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  )
}
