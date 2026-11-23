import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery } from "@tanstack/react-query"
import { Boxes, Images, Pencil, Plus, Shapes, Trash2 } from "lucide-react"
import { useEffect, useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import {
  type AssetModelPublic,
  AssetsService,
  type AssetTypePublic,
} from "@/client"
import { assetsListModelsOptions } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { Disclosure } from "@/components/Common/Disclosure"
import { EmptyState } from "@/components/Common/EmptyState"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import {
  type ExtraFields,
  type FieldDefinition,
  typeCategories,
  useAssetLookups,
  useAssetMutation,
} from "./common"
import { DocumentList } from "./Documents"
import { EditDialog } from "./EditDialog"
import { ExtraFieldsInputs, pickDefined } from "./ExtraFields"
import {
  cleanDefinitions,
  FieldDefinitionsEditor,
  fieldKey,
} from "./FieldDefinitionsEditor"
import { ImageGallery } from "./Images"
import { TypeTransferButtons } from "./StructuredImport"

type Category = keyof typeof typeCategories

const typeSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(128),
  key: z
    .string()
    .regex(/^[a-z][a-z0-9_]{0,63}$/, "Lowercase letters, digits and _"),
  category: z.enum([
    "computer",
    "virtual",
    "peripheral",
    "network",
    "iot",
    "enclosure",
    "other",
  ]),
  inventory_capable: z.boolean(),
})
type TypeValues = z.infer<typeof typeSchema>

function TypeDialog({
  type,
  onClose,
}: {
  type?: AssetTypePublic
  onClose: () => void
}) {
  const [fields, setFields] = useState<FieldDefinition[]>(
    type?.field_definitions ?? [],
  )
  const form = useForm<TypeValues>({
    resolver: zodResolver(typeSchema),
    defaultValues: {
      name: type?.name ?? "",
      key: type?.key ?? "",
      category: (type?.category as Category) ?? "other",
      inventory_capable: type?.inventory_capable ?? false,
    },
  })
  // New types derive their key from the name until the key is edited.
  const name = form.watch("name")
  useEffect(() => {
    if (!type && !form.getFieldState("key").isDirty)
      form.setValue("key", name.trim() ? fieldKey(name) : "")
  }, [name, type, form])
  const save = useAssetMutation(
    async (values: TypeValues) => {
      const body = {
        ...values,
        icon: type?.icon ?? null,
        field_definitions: cleanDefinitions(fields),
      }
      return type
        ? AssetsService.updateType({ path: { type_id: type.id }, body })
        : AssetsService.createType({ body })
    },
    type ? "Asset type saved" : "Asset type created",
    onClose,
  )
  return (
    <EditDialog
      wide
      title={type ? `Edit ${type.name}` : "New asset type"}
      description={
        type?.asset_count
          ? `${type.asset_count} assets use this type. Removed fields drop their values when an asset is saved next; new required fields must then be filled.`
          : "The type decides which custom fields its assets have."
      }
      pending={save.isPending}
      submitLabel={type ? "Save" : "Create type"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField form={form} name="name" label="Name" maxLength={128} />
        <TextField
          form={form}
          name="key"
          label="Key"
          maxLength={64}
          controlClassName="font-mono"
          description="Stable id for imports and the API."
        />
        <div className="space-y-2">
          <Label htmlFor="type-category">Category</Label>
          <NativeSelect id="type-category" {...form.register("category")}>
            {Object.entries(typeCategories).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
      </div>
      <CheckboxField
        form={form}
        name="inventory_capable"
        label="Can be inventoried automatically"
        description="Computers and servers that an agent or Wazuh can report (used in a later phase)."
      />
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Custom fields</legend>
        <FieldDefinitionsEditor value={fields} onChange={setFields} />
      </fieldset>
    </EditDialog>
  )
}

const modelSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(128),
  manufacturer_id: z.string(),
  part_number: z.string().trim().max(128),
  default_extra_fields: z.record(z.string(), z.unknown()),
})
type ModelValues = z.infer<typeof modelSchema>

function ModelDialog({
  type,
  model,
  onClose,
}: {
  type: AssetTypePublic
  model?: AssetModelPublic
  onClose: () => void
}) {
  const { companies } = useAssetLookups()
  const definitions = type.field_definitions.map((item) => ({
    ...item,
    required: false,
  }))
  const form = useForm<ModelValues>({
    resolver: zodResolver(modelSchema),
    defaultValues: {
      name: model?.name ?? "",
      manufacturer_id: model?.manufacturer_id ?? "",
      part_number: model?.part_number ?? "",
      default_extra_fields: model?.default_extra_fields ?? {},
    },
  })
  const save = useAssetMutation(
    async (values: ModelValues) => {
      const body = {
        ...values,
        type_id: type.id,
        manufacturer_id: values.manufacturer_id || null,
        part_number: values.part_number || null,
        default_extra_fields: pickDefined(
          definitions,
          values.default_extra_fields,
        ),
      }
      return model
        ? AssetsService.updateModel({ path: { model_id: model.id }, body })
        : AssetsService.createModel({ body })
    },
    model ? "Model saved" : "Model created",
    onClose,
  )
  return (
    <EditDialog
      title={model ? `Edit ${model.name}` : `New ${type.name} model`}
      description="Models group identical devices. Defaults prefill custom fields of new assets."
      pending={save.isPending}
      submitLabel={model ? "Save" : "Create model"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField form={form} name="name" label="Name" maxLength={128} />
        <div className="space-y-2">
          <Label htmlFor="model-manufacturer">Manufacturer</Label>
          <Controller
            control={form.control}
            name="manufacturer_id"
            render={({ field }) => (
              <SearchableSelect
                id="model-manufacturer"
                value={field.value}
                onValueChange={field.onChange}
                options={[
                  { value: "", label: "Unknown" },
                  ...(companies.data?.data ?? []).map((item) => ({
                    value: item.id,
                    label: item.name,
                  })),
                ]}
                searchPlaceholder="Search companies…"
              />
            )}
          />
        </div>
        <TextField
          form={form}
          name="part_number"
          label="Part number"
          maxLength={128}
        />
      </div>
      <Controller
        control={form.control}
        name="default_extra_fields"
        render={({ field }) => (
          <ExtraFieldsInputs
            legend="Defaults for new assets"
            definitions={definitions}
            values={field.value as ExtraFields}
            onChange={field.onChange}
          />
        )}
      />
    </EditDialog>
  )
}

function ModelFilesDialog({
  model,
  canWrite,
  onClose,
}: {
  model: AssetModelPublic
  canWrite: boolean
  onClose: () => void
}) {
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{model.name}: images &amp; documents</DialogTitle>
          <DialogDescription>
            Shown on every asset of this model, e.g. product photos, manuals and
            data sheets.
          </DialogDescription>
        </DialogHeader>
        <section className="space-y-2">
          <h3 className="text-sm font-medium">Images</h3>
          <ImageGallery
            target="model"
            targetId={model.id}
            canWrite={canWrite}
          />
        </section>
        <section className="space-y-2">
          <h3 className="text-sm font-medium">Documents</h3>
          <DocumentList
            target="model"
            targetId={model.id}
            canWrite={canWrite}
          />
        </section>
      </DialogContent>
    </Dialog>
  )
}

function TypeModels({
  type,
  canWrite,
  canManage,
}: {
  type: AssetTypePublic
  canWrite: boolean
  canManage: boolean
}) {
  const confirm = useConfirm()
  const [dialog, setDialog] = useState<{ model?: AssetModelPublic } | null>(
    null,
  )
  const [files, setFiles] = useState<AssetModelPublic | null>(null)
  const models = useQuery(
    assetsListModelsOptions({ query: { type_id: type.id, limit: 200 } }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteModel({ path: { model_id: id } }),
    "Model deleted",
  )
  return (
    <div className="space-y-2 pt-2">
      <QueryState
        pending={models.isPending}
        error={models.isError}
        loadingMessage="Loading models…"
        errorMessage="Could not load models."
        onRetry={() => void models.refetch()}
      />
      {models.data?.count === 0 && (
        <p className="text-sm text-muted-foreground">No models yet.</p>
      )}
      <ul className="divide-y">
        {models.data?.data.map((model) => (
          <li key={model.id} className="flex items-center gap-2 py-1.5">
            <span className="flex-1 text-sm">
              {model.manufacturer_name && (
                <span className="text-muted-foreground">
                  {model.manufacturer_name}{" "}
                </span>
              )}
              {model.name}
              {model.part_number && (
                <span className="text-xs text-muted-foreground">
                  {" "}
                  · {model.part_number}
                </span>
              )}
            </span>
            <RowActionsMenu
              label={`Actions for ${model.name}`}
              actions={[
                {
                  label: "Edit",
                  icon: <Pencil />,
                  onSelect: () => setDialog({ model }),
                  hidden: !canWrite,
                },
                {
                  label: "Images & documents",
                  icon: <Images />,
                  onSelect: () => setFiles(model),
                },
                {
                  label: "Delete",
                  icon: <Trash2 />,
                  destructive: true,
                  hidden: !canManage,
                  onSelect: async () => {
                    if (
                      await confirm({
                        title: `Delete ${model.name}?`,
                        description:
                          "Only models no asset uses can be deleted.",
                        confirmLabel: "Delete",
                        destructive: true,
                      })
                    )
                      remove.mutate(model.id)
                  },
                },
              ]}
            />
          </li>
        ))}
      </ul>
      {canWrite && (
        <Button variant="outline" size="sm" onClick={() => setDialog({})}>
          <Plus /> Add model
        </Button>
      )}
      {files && (
        <ModelFilesDialog
          model={files}
          canWrite={canWrite}
          onClose={() => setFiles(null)}
        />
      )}
      {dialog && (
        <ModelDialog
          type={type}
          model={dialog.model}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}

export function TypesPanel() {
  const { can } = useAuth()
  const confirm = useConfirm()
  const { types } = useAssetLookups()
  const [dialog, setDialog] = useState<{ type?: AssetTypePublic } | null>(null)
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteType({ path: { type_id: id } }),
    "Asset type deleted",
  )
  const canWrite = can("assets:write")
  const canManage = can("assets:manage")
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap justify-end gap-2">
        {canManage && (
          <>
            <TypeTransferButtons />
            <Button onClick={() => setDialog({})}>
              <Plus /> New type
            </Button>
          </>
        )}
      </div>
      <QueryState
        pending={types.isPending}
        error={types.isError}
        loadingMessage="Loading asset types…"
        errorMessage="Could not load asset types."
        onRetry={() => void types.refetch()}
        skeleton="cards"
      />
      {types.data?.count === 0 && (
        <EmptyState
          icon={Shapes}
          title="No asset types yet"
          description="Types such as monitor, server or Zigbee sensor define the custom fields of their assets."
        />
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {types.data?.data.map((type) => (
          <div key={type.id} className={cardVariants({ className: "p-4" })}>
            <div className="flex items-start gap-3">
              <Boxes className="mt-0.5 size-5 text-muted-foreground" />
              <div className="min-w-0 flex-1">
                <h3 className="font-medium">{type.name}</h3>
                <p className="text-xs text-muted-foreground">
                  <code>{type.key}</code> ·{" "}
                  {typeCategories[type.category as Category] ?? type.category} ·{" "}
                  {type.asset_count} assets
                </p>
              </div>
              <RowActionsMenu
                label={`Actions for ${type.name}`}
                actions={[
                  {
                    label: "Edit",
                    icon: <Pencil />,
                    onSelect: () => setDialog({ type }),
                    hidden: !canManage,
                  },
                  {
                    label: "Delete",
                    icon: <Trash2 />,
                    destructive: true,
                    hidden: !canManage,
                    onSelect: async () => {
                      if (
                        await confirm({
                          title: `Delete ${type.name}?`,
                          description:
                            "Only types without assets and models can be deleted.",
                          confirmLabel: "Delete",
                          destructive: true,
                        })
                      )
                        remove.mutate(type.id)
                    },
                  },
                ]}
              />
            </div>
            <div className="mt-2 flex flex-wrap gap-1">
              {type.field_definitions.map((field) => (
                <Badge key={field.key} variant="outline">
                  {field.label}
                  {field.required ? " *" : ""}
                </Badge>
              ))}
            </div>
            <Disclosure summary="Models" className="mt-3">
              <TypeModels
                type={type}
                canWrite={canWrite}
                canManage={canManage}
              />
            </Disclosure>
          </div>
        ))}
      </div>
      {dialog && (
        <TypeDialog type={dialog.type} onClose={() => setDialog(null)} />
      )}
    </div>
  )
}
