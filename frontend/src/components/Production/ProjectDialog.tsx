import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import { ProductionService, type ProjectDetail } from "@/client"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import {
  Swatch,
  useFilamentLibrary,
} from "@/components/Printers/Filament/Filament"
import { GROUPS_LIST_ID, GroupSuggestions } from "@/components/Printers/Groups"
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
import { NativeSelect } from "@/components/ui/native-select"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { projectStatuses, refreshProduction } from "./common"

const schema = z.object({
  name: z.string().trim().min(1, "Name is required").max(128),
  description: z.string().max(10000),
  status: z.enum(["draft", "active", "paused", "completed"]),
  priority: z.number().int().min(0).max(10000),
  auto_dispatch: z.boolean(),
  printer_group: z.string().max(128),
  filament_type: z.string().max(64),
  filament_color: z.string().max(64),
})
type Values = z.infer<typeof schema>

/** Create or edit a project; `project` switches to edit mode. */
export function ProjectDialog({
  project,
  onClose,
  onSaved,
}: {
  project?: ProjectDetail
  onClose: () => void
  onSaved: (project: ProjectDetail) => void
}) {
  const cache = useQueryClient()
  const library = useFilamentLibrary()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: project?.name ?? "",
      description: project?.description ?? "",
      status: project?.status ?? "draft",
      priority: project?.priority ?? 100,
      auto_dispatch: project?.auto_dispatch ?? false,
      printer_group: project?.printer_group ?? "",
      filament_type: project?.filament_type ?? "",
      filament_color: project?.filament_color ?? "",
    },
  })
  const material = form.watch("filament_type")
  const type = library.data?.types.find((item) => item.name === material)
  const colors =
    library.data?.colors.filter((item) => item.type_id === type?.id) ?? []
  const save = useMutation({
    mutationFn: async (values: Values) => {
      const body = {
        ...values,
        printer_group: values.printer_group || null,
        filament_type: values.filament_type || null,
        filament_color: values.filament_color || null,
      }
      return (
        project
          ? await ProductionService.updateProject({
              path: { project_id: project.id },
              body,
            })
          : await ProductionService.createProject({ body })
      ).data
    },
    onSuccess: (saved) => {
      showSuccessToast(project ? "Project saved" : "Project created")
      void refreshProduction(cache)
      onSaved(saved)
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
      <DialogContent className="sm:max-w-xl" showCloseButton={!save.isPending}>
        <DialogHeader>
          <DialogTitle>
            {project ? `Edit ${project.name}` : "New project"}
          </DialogTitle>
          <DialogDescription>
            Active projects with automatic dispatch fill idle printers by
            priority. Every finished plate needs an operator confirmation.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => save.mutate(values))}
        >
          <TextField form={form} name="name" label="Name" maxLength={128} />
          <TextField
            form={form}
            name="description"
            label="Description"
            multiline
            rows={2}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="project-status">Status</Label>
              <NativeSelect id="project-status" {...form.register("status")}>
                {Object.entries(projectStatuses).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </NativeSelect>
            </div>
            <TextField
              form={form}
              name="priority"
              label="Priority"
              type="number"
              min={0}
              max={10000}
              description="Lower numbers are printed first."
            />
            <TextField
              form={form}
              name="printer_group"
              label="Printer group"
              placeholder="Any group"
              maxLength={128}
              list={GROUPS_LIST_ID}
              autoComplete="off"
            />
            <GroupSuggestions />
            <div />
            <div className="space-y-2">
              <Label htmlFor="project-material">Required material</Label>
              <Controller
                control={form.control}
                name="filament_type"
                render={({ field }) => (
                  <SearchableSelect
                    id="project-material"
                    value={field.value}
                    onValueChange={(next) => {
                      field.onChange(next)
                      form.setValue("filament_color", "", {
                        shouldDirty: true,
                      })
                    }}
                    options={[
                      { value: "", label: "Any material" },
                      ...(library.data?.types ?? []).map((item) => ({
                        value: item.name,
                        label: item.name,
                      })),
                    ]}
                    searchPlaceholder="Search materials…"
                    emptyMessage="No matching material."
                  />
                )}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="project-color">Required color</Label>
              <Controller
                control={form.control}
                name="filament_color"
                render={({ field }) => (
                  <SearchableSelect
                    id="project-color"
                    value={field.value}
                    disabled={!material || !colors.length}
                    onValueChange={field.onChange}
                    options={[
                      { value: "", label: "Any color" },
                      ...colors.map((item) => ({
                        value: item.name,
                        label: item.name,
                        icon: <Swatch hex={item.hex_color} />,
                      })),
                    ]}
                    searchPlaceholder="Search colors…"
                    emptyMessage="No matching color."
                  />
                )}
              />
            </div>
          </div>
          <CheckboxField
            form={form}
            name="auto_dispatch"
            label="Dispatch automatically"
            description="Start plates on idle, released printers that match model, group and material."
          />
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={save.isPending}>
              {project ? "Save" : "Create project"}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
