import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import { type PartPublic, ProductionService } from "@/client"
import { printFilesListFilesOptions } from "@/client/@tanstack/react-query.gen"
import { TextField } from "@/components/Common/FormFields"
import { formatDuration } from "@/components/Printers/SendToPrinterDialog"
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
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { refreshProduction } from "./common"

const schema = z.object({
  name: z.string().trim().min(1, "Name is required").max(128),
  target_qty: z.number().int().min(1, "At least 1").max(1_000_000),
  completed_qty: z.number().int().min(0).max(10_000_000),
  file_ids: z.array(z.string()),
})
type Values = z.infer<typeof schema>

/** Create a part in a project, or edit one (including counter correction). */
export function PartDialog({
  projectId,
  part,
  onClose,
}: {
  projectId: string
  part?: PartPublic
  onClose: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const files = useQuery(printFilesListFilesOptions({ query: { limit: 100 } }))
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: part?.name ?? "",
      target_qty: part?.target_qty ?? 1,
      completed_qty: part?.completed_qty ?? 0,
      file_ids: part?.files.map((file) => file.id) ?? [],
    },
  })
  const save = useMutation({
    mutationFn: (values: Values) =>
      part
        ? ProductionService.updatePart({
            path: { part_id: part.id },
            body: values,
          })
        : ProductionService.createPart({
            path: { project_id: projectId },
            body: {
              name: values.name,
              target_qty: values.target_qty,
              file_ids: values.file_ids,
            },
          }),
    onSuccess: () => {
      showSuccessToast(part ? "Part saved" : "Part added")
      void refreshProduction(cache)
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
      <DialogContent className="sm:max-w-xl" showCloseButton={!save.isPending}>
        <DialogHeader>
          <DialogTitle>{part ? `Edit ${part.name}` : "Add part"}</DialogTitle>
          <DialogDescription>
            Attach one print file per printer model. Plates are credited with
            the good quantity an operator confirms.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => save.mutate(values))}
        >
          <TextField form={form} name="name" label="Name" maxLength={128} />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              form={form}
              name="target_qty"
              label="Target quantity"
              type="number"
              min={1}
            />
            {part && (
              <TextField
                form={form}
                name="completed_qty"
                label="Completed (correction)"
                type="number"
                min={0}
                description="Changes reopen or complete the project."
              />
            )}
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Print files</legend>
            {files.data?.count === 0 && (
              <p className="text-sm text-muted-foreground">
                No print files uploaded yet. Upload them under Print files.
              </p>
            )}
            <Controller
              control={form.control}
              name="file_ids"
              render={({ field }) => (
                <div className="max-h-56 space-y-2 overflow-y-auto rounded-md border p-2">
                  {files.data?.data.map((file) => (
                    <div key={file.id} className="flex items-center gap-2">
                      <Checkbox
                        id={`part-file-${file.id}`}
                        checked={field.value.includes(file.id)}
                        onCheckedChange={(checked) =>
                          field.onChange(
                            checked === true
                              ? [...field.value, file.id]
                              : field.value.filter((id) => id !== file.id),
                          )
                        }
                      />
                      <Label
                        htmlFor={`part-file-${file.id}`}
                        className="flex-col items-start gap-0 font-normal"
                      >
                        <span>{file.filename}</span>
                        <span className="text-xs text-muted-foreground">
                          {[
                            file.printer_model ?? "Any printer",
                            file.filament_type,
                            `${file.parts_per_plate} per plate`,
                            formatDuration(file.estimated_seconds),
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      </Label>
                    </div>
                  ))}
                </div>
              )}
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
            <LoadingButton type="submit" loading={save.isPending}>
              {part ? "Save" : "Add part"}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
