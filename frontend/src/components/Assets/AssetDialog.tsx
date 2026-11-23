import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { Controller, type FieldErrors, useForm } from "react-hook-form"
import { z } from "zod"
import { type AssetPublic, type AssetStatus, AssetsService } from "@/client"
import {
  assetsListAssetsOptions,
  assetsListModelsOptions,
} from "@/client/@tanstack/react-query.gen"
import { TextField } from "@/components/Common/FormFields"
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import {
  type ExtraFields,
  locationOptions,
  ownershipLabels,
  refreshAssets,
  statusLabels,
  useAssetLookups,
} from "./common"
import {
  ExtraFieldsInputs,
  pickDefined,
  usePrefilledDefaults,
} from "./ExtraFields"
import { SelectField } from "./Pickers"

const optional = (max: number) => z.string().trim().max(max)
const schema = z.object({
  name: z.string().trim().min(1, "Name is required").max(128),
  type_id: z.string().min(1, "Choose a type"),
  model_id: z.string(),
  status: z.enum([
    "ordered",
    "in_stock",
    "in_use",
    "repair",
    "retired",
    "disposed",
  ]),
  asset_tag: optional(64),
  serial_number: optional(128),
  hostname: optional(255),
  ownership: z.enum(["owned", "leased", "rented", "cloud"]),
  manufacturer_id: z.string(),
  location_id: z.string(),
  person_id: z.string(),
  parent_id: z.string(),
  supplier_id: z.string(),
  purchase_date: z.string(),
  purchase_price: z
    .string()
    .trim()
    .regex(/^(\d{1,10}([.,]\d{1,2})?)?$/, "Up to two decimals"),
  currency: z
    .string()
    .trim()
    .regex(/^([A-Za-z]{3})?$/, "Three-letter code, e.g. EUR"),
  order_number: optional(64),
  warranty_end_date: z.string(),
  in_service_date: z.string(),
  retired_date: z.string(),
  notes: optional(10000),
  extra_fields: z.record(z.string(), z.unknown()),
})
type Values = z.infer<typeof schema>
type Tab = "general" | "purchase" | "custom"

const PURCHASE_FIELDS = new Set<keyof Values>([
  "ownership",
  "supplier_id",
  "purchase_date",
  "purchase_price",
  "currency",
  "order_number",
  "warranty_end_date",
  "in_service_date",
  "retired_date",
])

/** Tab that holds the first invalid field, so the message is visible. */
const tabOf = (errors: FieldErrors<Values>): Tab =>
  Object.keys(errors).every((key) => PURCHASE_FIELDS.has(key as keyof Values))
    ? "purchase"
    : "general"

const NONE = ""
const orNull = (value: string) => (value.trim() ? value.trim() : null)

/** Create or edit an asset; `asset` switches to edit mode. */
export function AssetDialog({
  asset,
  defaults,
  onClose,
  onSaved,
}: {
  asset?: AssetPublic
  /** Prefill for new assets, e.g. the location of the current filter. */
  defaults?: Partial<Pick<Values, "type_id" | "location_id" | "parent_id">>
  onClose: () => void
  onSaved: (asset: AssetPublic) => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const { types, locations, people, companies } = useAssetLookups()
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: asset?.name ?? "",
      type_id: asset?.type_id ?? defaults?.type_id ?? "",
      model_id: asset?.model_id ?? NONE,
      status: asset?.status ?? "in_stock",
      asset_tag: asset?.asset_tag ?? "",
      serial_number: asset?.serial_number ?? "",
      hostname: asset?.hostname ?? "",
      ownership: asset?.ownership ?? "owned",
      manufacturer_id: asset?.manufacturer_id ?? NONE,
      location_id: asset?.location_id ?? defaults?.location_id ?? NONE,
      person_id: asset?.person_id ?? NONE,
      parent_id: asset?.parent_id ?? defaults?.parent_id ?? NONE,
      supplier_id: asset?.supplier_id ?? NONE,
      purchase_date: asset?.purchase_date ?? "",
      purchase_price: asset?.purchase_price?.toFixed(2) ?? "",
      currency: asset?.currency ?? "",
      order_number: asset?.order_number ?? "",
      warranty_end_date: asset?.warranty_end_date ?? "",
      in_service_date: asset?.in_service_date ?? "",
      retired_date: asset?.retired_date ?? "",
      notes: asset?.notes ?? "",
      extra_fields: asset?.extra_fields ?? {},
    },
  })
  const [tab, setTab] = useState<Tab>("general")
  const typeId = form.watch("type_id")
  const type = types.data?.data.find((item) => item.id === typeId)
  const definitions = type?.field_definitions ?? []
  const models = useQuery({
    ...assetsListModelsOptions({ query: { type_id: typeId, limit: 200 } }),
    enabled: !!typeId,
  })
  const modelId = form.watch("model_id")
  usePrefilledDefaults(
    definitions,
    models.data?.data.find((item) => item.id === modelId)?.default_extra_fields,
    () => form.getValues("extra_fields") as ExtraFields,
    (values) => form.setValue("extra_fields", values),
  )
  // Candidates for "installed in"; capped like the other lookups.
  const parents = useQuery(
    assetsListAssetsOptions({ query: { limit: 200, sort: "name" } }),
  )

  const save = useMutation({
    mutationFn: async (values: Values) => {
      const body = {
        name: values.name,
        type_id: values.type_id,
        model_id: orNull(values.model_id),
        asset_tag: orNull(values.asset_tag),
        serial_number: orNull(values.serial_number),
        hostname: orNull(values.hostname),
        ownership: values.ownership,
        manufacturer_id: orNull(values.manufacturer_id),
        location_id: orNull(values.location_id),
        person_id: orNull(values.person_id),
        parent_id: orNull(values.parent_id),
        supplier_id: orNull(values.supplier_id),
        purchase_date: orNull(values.purchase_date),
        purchase_price: orNull(values.purchase_price.replace(",", ".")),
        currency: orNull(values.currency.toUpperCase()),
        order_number: orNull(values.order_number),
        warranty_end_date: orNull(values.warranty_end_date),
        in_service_date: orNull(values.in_service_date),
        retired_date: orNull(values.retired_date),
        notes: orNull(values.notes),
        extra_fields: pickDefined(definitions, values.extra_fields),
      }
      return (
        asset
          ? await AssetsService.updateAsset({
              path: { asset_id: asset.id },
              body,
            })
          : await AssetsService.createAsset({
              body: { ...body, status: values.status as AssetStatus },
            })
      ).data
    },
    onSuccess: (saved) => {
      showSuccessToast(asset ? "Asset saved" : "Asset created")
      void refreshAssets(cache)
      onSaved(saved)
    },
    onError: handleError.bind(showErrorToast),
  })

  // Companies with the manufacturer role first, then the rest.
  const manufacturerOptions = [...(companies.data?.data ?? [])]
    .sort(
      (a, b) =>
        Number(b.roles.includes("manufacturer")) -
        Number(a.roles.includes("manufacturer")),
    )
    .map((item) => ({ value: item.id, label: item.name }))
  const companyOptions = [
    { value: NONE, label: "None" },
    ...(companies.data?.data ?? []).map((item) => ({
      value: item.id,
      label: item.name,
    })),
  ]

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !save.isPending) onClose()
      }}
    >
      <DialogContent
        className="max-h-[90vh] overflow-y-auto sm:max-w-2xl"
        showCloseButton={!save.isPending}
      >
        <DialogHeader>
          <DialogTitle>
            {asset ? `Edit ${asset.name}` : "New asset"}
          </DialogTitle>
          <DialogDescription>
            {asset
              ? "Changes are recorded in the asset history. The status changes through its own action."
              : "The type decides which custom fields the asset has."}
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={form.handleSubmit(
            (values) => save.mutate(values),
            (errors) => setTab(tabOf(errors)),
          )}
        >
          <Tabs value={tab} onValueChange={(next) => setTab(next as Tab)}>
            <TabsList>
              <TabsTrigger value="general">General</TabsTrigger>
              <TabsTrigger value="purchase">Purchase &amp; dates</TabsTrigger>
              {definitions.length > 0 && (
                <TabsTrigger value="custom">Custom fields</TabsTrigger>
              )}
            </TabsList>
            <TabsContent value="general" className="space-y-4 pt-2">
              <TextField form={form} name="name" label="Name" maxLength={128} />
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="asset-type">Type</Label>
                  <NativeSelect
                    id="asset-type"
                    aria-invalid={!!form.formState.errors.type_id}
                    {...form.register("type_id", {
                      onChange: () =>
                        form.setValue("model_id", NONE, { shouldDirty: true }),
                    })}
                  >
                    <option value="">Choose a type…</option>
                    {(types.data?.data ?? []).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))}
                  </NativeSelect>
                  {form.formState.errors.type_id && (
                    <p className="text-sm text-destructive">
                      {form.formState.errors.type_id.message}
                    </p>
                  )}
                </div>
                <Controller
                  control={form.control}
                  name="model_id"
                  render={({ field }) => (
                    <SelectField
                      id="asset-model"
                      label="Model"
                      value={field.value}
                      disabled={!typeId}
                      onChange={field.onChange}
                      options={[
                        { value: NONE, label: "No model" },
                        ...(models.data?.data ?? []).map((item) => ({
                          value: item.id,
                          label: item.name,
                          description: item.manufacturer_name ?? undefined,
                        })),
                      ]}
                    />
                  )}
                />
                <Controller
                  control={form.control}
                  name="manufacturer_id"
                  render={({ field }) => {
                    const fromModel = models.data?.data.find(
                      (item) => item.id === modelId,
                    )?.manufacturer_name
                    return (
                      <SelectField
                        id="asset-manufacturer"
                        label="Manufacturer"
                        value={field.value}
                        onChange={field.onChange}
                        options={[
                          {
                            value: NONE,
                            label: fromModel
                              ? `From model (${fromModel})`
                              : "Unknown",
                          },
                          ...manufacturerOptions,
                        ]}
                      />
                    )
                  }}
                />
                {!asset && (
                  <div className="space-y-2">
                    <Label htmlFor="asset-status">Status</Label>
                    <NativeSelect
                      id="asset-status"
                      {...form.register("status")}
                    >
                      {Object.entries(statusLabels).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </NativeSelect>
                  </div>
                )}
                <TextField
                  form={form}
                  name="asset_tag"
                  label="Asset tag"
                  maxLength={64}
                  autoComplete="off"
                />
                <TextField
                  form={form}
                  name="serial_number"
                  label="Serial number"
                  maxLength={128}
                  autoComplete="off"
                />
                <TextField
                  form={form}
                  name="hostname"
                  label="Hostname"
                  maxLength={255}
                  autoComplete="off"
                />
                <Controller
                  control={form.control}
                  name="location_id"
                  render={({ field }) => (
                    <SelectField
                      id="asset-location"
                      label="Location"
                      value={field.value}
                      onChange={field.onChange}
                      options={locationOptions(locations.data?.data ?? [])}
                    />
                  )}
                />
                <Controller
                  control={form.control}
                  name="person_id"
                  render={({ field }) => (
                    <SelectField
                      id="asset-person"
                      label="Assigned to"
                      value={field.value}
                      onChange={field.onChange}
                      options={[
                        { value: NONE, label: "Nobody" },
                        ...(people.data?.data ?? []).map((item) => ({
                          value: item.id,
                          label: item.display_name,
                          description: item.department ?? undefined,
                        })),
                      ]}
                    />
                  )}
                />
                <Controller
                  control={form.control}
                  name="parent_id"
                  render={({ field }) => (
                    <SelectField
                      id="asset-parent"
                      label="Installed in"
                      value={field.value}
                      onChange={field.onChange}
                      options={[
                        {
                          value: NONE,
                          label: "Not installed in another asset",
                        },
                        ...(parents.data?.data ?? [])
                          .filter((item) => item.id !== asset?.id)
                          .map((item) => ({
                            value: item.id,
                            label: item.name,
                            description: item.type_name,
                          })),
                      ]}
                    />
                  )}
                />
              </div>
              <TextField
                form={form}
                name="notes"
                label="Notes"
                multiline
                rows={3}
              />
            </TabsContent>
            <TabsContent value="purchase" className="space-y-4 pt-2">
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="asset-ownership">Ownership</Label>
                  <NativeSelect
                    id="asset-ownership"
                    {...form.register("ownership")}
                  >
                    {Object.entries(ownershipLabels).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </NativeSelect>
                </div>
                <Controller
                  control={form.control}
                  name="supplier_id"
                  render={({ field }) => (
                    <SelectField
                      id="asset-supplier"
                      label="Supplier"
                      value={field.value}
                      onChange={field.onChange}
                      options={companyOptions}
                    />
                  )}
                />
                <TextField
                  form={form}
                  name="purchase_date"
                  label="Purchase date"
                  type="date"
                />
                <TextField
                  form={form}
                  name="order_number"
                  label="Order number"
                  maxLength={64}
                />
                <TextField
                  form={form}
                  name="purchase_price"
                  label="Purchase price (net)"
                  inputMode="decimal"
                  placeholder="0.00"
                />
                <TextField
                  form={form}
                  name="currency"
                  label="Currency"
                  maxLength={3}
                  placeholder="EUR"
                />
                <TextField
                  form={form}
                  name="warranty_end_date"
                  label="Warranty until"
                  type="date"
                />
                <TextField
                  form={form}
                  name="in_service_date"
                  label="In service since"
                  type="date"
                  description="Set automatically when the status first becomes “In use”."
                />
                <TextField
                  form={form}
                  name="retired_date"
                  label="Retired on"
                  type="date"
                  description="Set automatically when the asset is retired."
                />
              </div>
            </TabsContent>
            {definitions.length > 0 && (
              <TabsContent value="custom" className="pt-2">
                <Controller
                  control={form.control}
                  name="extra_fields"
                  render={({ field }) => (
                    <ExtraFieldsInputs
                      legend={`${type?.name ?? "Type"} fields`}
                      definitions={definitions}
                      values={field.value as ExtraFields}
                      onChange={field.onChange}
                    />
                  )}
                />
              </TabsContent>
            )}
          </Tabs>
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
              {asset ? "Save" : "Create asset"}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
