import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery } from "@tanstack/react-query"
import {
  Eye,
  KeyRound,
  Package,
  Pencil,
  Plus,
  Trash2,
  Unlink,
} from "lucide-react"
import { useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import {
  AssetsService,
  type LicensePublic,
  type SoftwareProductPublic,
} from "@/client"
import {
  assetsListAssignmentsOptions,
  assetsListContractsOptions,
  assetsListLicensesOptions,
  assetsListProductsOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { DetailPanel } from "@/components/Common/DetailPanel"
import { EmptyState } from "@/components/Common/EmptyState"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { formatMoney } from "@/components/Printers/Costs/format"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { type ExtraFields, useAssetMutation, useFieldSet } from "./common"
import { DocumentList } from "./Documents"
import { EditDialog } from "./EditDialog"
import {
  CustomFieldsSection,
  ExtraFieldsInputs,
  pickDefined,
  usePrefilledDefaults,
} from "./ExtraFields"
import { SelectField, usePickerOptions } from "./Pickers"

export const licenseTypes = {
  perpetual: "Perpetual",
  subscription: "Subscription",
  oem: "OEM",
  volume: "Volume",
  free: "Free",
} as const

export const formatDate = (value: string | null | undefined) =>
  value ? new Date(`${value}T00:00:00`).toLocaleDateString() : "—"

/** Days until a date (negative = past). */
export const daysUntil = (value: string) =>
  Math.round(
    (new Date(`${value}T00:00:00`).getTime() -
      new Date(new Date().toDateString()).getTime()) /
      86_400_000,
  )

/** Date with a warning badge when it is close or past. */
export function DueDate({
  value,
  soon = 30,
}: {
  value: string | null
  soon?: number
}) {
  if (!value) return <span className="text-muted-foreground">—</span>
  const days = daysUntil(value)
  return (
    <span className="inline-flex items-center gap-2">
      {formatDate(value)}
      {days < 0 ? (
        <Badge variant="danger">past</Badge>
      ) : days <= soon ? (
        <Badge variant="warning">in {days} d</Badge>
      ) : null}
    </span>
  )
}

const productSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(255),
  manufacturer_id: z.string(),
  notes: z.string().max(10000),
})

function ProductDialog({
  product,
  onClose,
}: {
  product?: SoftwareProductPublic
  onClose: () => void
}) {
  const options = usePickerOptions()
  const form = useForm<z.infer<typeof productSchema>>({
    resolver: zodResolver(productSchema),
    defaultValues: {
      name: product?.name ?? "",
      manufacturer_id: product?.manufacturer_id ?? "",
      notes: product?.notes ?? "",
    },
  })
  const save = useAssetMutation(
    async (values: z.infer<typeof productSchema>) => {
      const body = {
        name: values.name,
        manufacturer_id: values.manufacturer_id || null,
        notes: values.notes.trim() || null,
        match_patterns: product?.match_patterns ?? [],
        ignored: product?.ignored ?? false,
      }
      return product
        ? AssetsService.updateProduct({
            path: { product_id: product.id },
            body,
          })
        : AssetsService.createProduct({ body })
    },
    product ? "Product saved" : "Product created",
    onClose,
  )
  return (
    <EditDialog
      title={product ? `Edit ${product.name}` : "New software product"}
      description="A software title licenses belong to, e.g. an office suite or an IDE."
      pending={save.isPending}
      submitLabel={product ? "Save" : "Create product"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <TextField form={form} name="name" label="Name" maxLength={255} />
      <Controller
        control={form.control}
        name="manufacturer_id"
        render={({ field }) => (
          <SelectField
            id="product-manufacturer"
            label="Manufacturer"
            value={field.value}
            onChange={field.onChange}
            options={options.companies("Unknown")}
          />
        )}
      />
      <TextField form={form} name="notes" label="Notes" multiline rows={2} />
    </EditDialog>
  )
}

function ProductsDialog({ onClose }: { onClose: () => void }) {
  const { can } = useAuth()
  const confirm = useConfirm()
  const [editing, setEditing] = useState<{
    product?: SoftwareProductPublic
  } | null>(null)
  const products = useQuery(
    assetsListProductsOptions({ query: { limit: 200 } }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteProduct({ path: { product_id: id } }),
    "Product deleted",
  )
  return (
    <EditDialog
      title="Software products"
      description="Titles that licenses refer to."
      pending={false}
      submitLabel="Done"
      onSubmit={onClose}
      onClose={onClose}
    >
      <QueryState
        pending={products.isPending}
        error={products.isError}
        loadingMessage="Loading products…"
        errorMessage="Could not load products."
      />
      <ul className="divide-y rounded-md border">
        {products.data?.data.map((product) => (
          <li key={product.id} className="flex items-center gap-2 p-2 text-sm">
            <span className="flex-1">
              {product.manufacturer_name && (
                <span className="text-muted-foreground">
                  {product.manufacturer_name}{" "}
                </span>
              )}
              {product.name}
              <span className="text-xs text-muted-foreground">
                {" "}
                · {product.license_count} licenses
              </span>
            </span>
            <RowActionsMenu
              label={`Actions for ${product.name}`}
              actions={[
                {
                  label: "Edit",
                  icon: <Pencil />,
                  onSelect: () => setEditing({ product }),
                  hidden: !can("assets:write"),
                },
                {
                  label: "Delete",
                  icon: <Trash2 />,
                  destructive: true,
                  hidden: !can("assets:manage"),
                  onSelect: async () => {
                    if (
                      await confirm({
                        title: `Delete ${product.name}?`,
                        description:
                          "Only products without licenses can be deleted.",
                        confirmLabel: "Delete",
                        destructive: true,
                      })
                    )
                      remove.mutate(product.id)
                  },
                },
              ]}
            />
          </li>
        ))}
      </ul>
      {can("assets:write") && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => setEditing({})}
        >
          <Plus /> New product
        </Button>
      )}
      {editing && (
        <ProductDialog
          product={editing.product}
          onClose={() => setEditing(null)}
        />
      )}
    </EditDialog>
  )
}

const licenseSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(255),
  product_id: z.string(),
  license_type: z.enum(["perpetual", "subscription", "oem", "volume", "free"]),
  seats: z.string().regex(/^(\d{1,7})?$/, "Whole number or empty"),
  valid_from_date: z.string(),
  expires_date: z.string(),
  purchase_date: z.string(),
  cost: z.string().regex(/^(\d{1,10}([.,]\d{1,2})?)?$/, "Up to two decimals"),
  currency: z.string().regex(/^([A-Za-z]{3})?$/, "e.g. EUR"),
  supplier_id: z.string(),
  order_number: z.string().max(64),
  license_key: z.string().max(10000),
  remove_key: z.boolean(),
  notes: z.string().max(10000),
  extra_fields: z.record(z.string(), z.unknown()),
})
type LicenseValues = z.infer<typeof licenseSchema>

function LicenseDialog({
  license,
  onClose,
}: {
  license?: LicensePublic
  onClose: () => void
}) {
  const options = usePickerOptions()
  const definitions = useFieldSet("license")
  const products = useQuery(
    assetsListProductsOptions({ query: { limit: 200 } }),
  )
  const [newProduct, setNewProduct] = useState(false)
  const form = useForm<LicenseValues>({
    resolver: zodResolver(licenseSchema),
    defaultValues: {
      name: license?.name ?? "",
      product_id: license?.product_id ?? "",
      license_type: license?.license_type ?? "perpetual",
      seats: license?.seats?.toString() ?? "",
      valid_from_date: license?.valid_from_date ?? "",
      expires_date: license?.expires_date ?? "",
      purchase_date: license?.purchase_date ?? "",
      cost: license?.cost?.toFixed(2) ?? "",
      currency: license?.currency ?? "",
      supplier_id: license?.supplier_id ?? "",
      order_number: license?.order_number ?? "",
      license_key: "",
      remove_key: false,
      notes: license?.notes ?? "",
      extra_fields: license?.extra_fields ?? {},
    },
  })
  usePrefilledDefaults(
    definitions,
    undefined,
    () => form.getValues("extra_fields") as ExtraFields,
    (values) => form.setValue("extra_fields", values),
  )
  const save = useAssetMutation(
    async (values: LicenseValues) => {
      const body = {
        name: values.name,
        product_id: values.product_id || null,
        license_type: values.license_type,
        seats: values.seats ? Number(values.seats) : null,
        valid_from_date: values.valid_from_date || null,
        expires_date: values.expires_date || null,
        purchase_date: values.purchase_date || null,
        cost: values.cost ? values.cost.replace(",", ".") : null,
        currency: values.currency ? values.currency.toUpperCase() : null,
        supplier_id: values.supplier_id || null,
        order_number: values.order_number.trim() || null,
        notes: values.notes.trim() || null,
        license_key: values.license_key || null,
        extra_fields: pickDefined(definitions, values.extra_fields),
      }
      return license
        ? AssetsService.updateLicense({
            path: { license_id: license.id },
            body: { ...body, remove_key: values.remove_key },
          })
        : AssetsService.createLicense({ body })
    },
    license ? "License saved" : "License created",
    onClose,
  )
  return (
    <EditDialog
      wide
      title={license ? `Edit ${license.name}` : "New license"}
      description="The license key is stored encrypted; only users with assets:manage can reveal it."
      pending={save.isPending}
      submitLabel={license ? "Save" : "Create license"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField form={form} name="name" label="Name" maxLength={255} />
        <div className="flex items-end gap-2">
          <div className="flex-1">
            <Controller
              control={form.control}
              name="product_id"
              render={({ field }) => (
                <SelectField
                  id="license-product"
                  label="Product"
                  value={field.value}
                  onChange={field.onChange}
                  options={[
                    { value: "", label: "No product" },
                    ...(products.data?.data ?? []).map((item) => ({
                      value: item.id,
                      label: item.name,
                      description: item.manufacturer_name ?? undefined,
                    })),
                  ]}
                />
              )}
            />
          </div>
          <Button
            type="button"
            variant="outline"
            onClick={() => setNewProduct(true)}
          >
            <Plus /> New
          </Button>
        </div>
        <div className="space-y-2">
          <Label htmlFor="license-type">Type</Label>
          <NativeSelect id="license-type" {...form.register("license_type")}>
            {Object.entries(licenseTypes).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <TextField
          form={form}
          name="seats"
          label="Seats"
          inputMode="numeric"
          placeholder="Unlimited"
        />
        <TextField
          form={form}
          name="valid_from_date"
          label="Valid from"
          type="date"
        />
        <TextField
          form={form}
          name="expires_date"
          label="Expires"
          type="date"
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
          name="cost"
          label="Cost (net)"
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
        <Controller
          control={form.control}
          name="supplier_id"
          render={({ field }) => (
            <SelectField
              id="license-supplier"
              label="Supplier"
              value={field.value}
              onChange={field.onChange}
              options={options.companies("None")}
            />
          )}
        />
        <TextField
          form={form}
          name="license_key"
          label="License key"
          type="password"
          autoComplete="off"
          placeholder={license?.has_key ? "Stored – leave empty to keep" : ""}
        />
      </div>
      {license?.has_key && (
        <CheckboxField
          form={form}
          name="remove_key"
          label="Remove the stored key"
        />
      )}
      <TextField form={form} name="notes" label="Notes" multiline rows={2} />
      <Controller
        control={form.control}
        name="extra_fields"
        render={({ field }) => (
          <ExtraFieldsInputs
            definitions={definitions}
            values={field.value as ExtraFields}
            onChange={field.onChange}
          />
        )}
      />
      {newProduct && <ProductDialog onClose={() => setNewProduct(false)} />}
    </EditDialog>
  )
}

/** Seats of a license: assign assets or people, free seats. */
function Assignments({
  license,
  canWrite,
}: {
  license: LicensePublic
  canWrite: boolean
}) {
  const options = usePickerOptions()
  const [target, setTarget] = useState<"asset" | "person">("asset")
  const [choice, setChoice] = useState("")
  const assignments = useQuery(
    assetsListAssignmentsOptions({ query: { license_id: license.id } }),
  )
  const assign = useAssetMutation(
    () =>
      AssetsService.assignLicense({
        path: { license_id: license.id },
        body: target === "asset" ? { asset_id: choice } : { person_id: choice },
      }),
    "Seat assigned",
    () => setChoice(""),
  )
  const remove = useAssetMutation(
    (id: string) =>
      AssetsService.removeAssignment({ path: { assignment_id: id } }),
    "Seat freed",
  )
  const full = license.seats != null && license.used_seats >= license.seats
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        {license.used_seats} of {license.seats ?? "unlimited"} seats in use
      </p>
      <ul className="divide-y rounded-md border text-sm">
        {assignments.data?.data.map((item) => (
          <li key={item.id} className="flex items-center gap-2 p-2">
            <span className="flex-1">
              {item.asset_name ?? item.person_name}
              <span className="text-xs text-muted-foreground">
                {" "}
                · {item.asset_id ? "asset" : "person"}
              </span>
            </span>
            {canWrite && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => remove.mutate(item.id)}
                aria-label={`Free seat of ${item.asset_name ?? item.person_name}`}
              >
                <Unlink />
              </Button>
            )}
          </li>
        ))}
        {assignments.data?.data.length === 0 && (
          <li className="p-2 text-muted-foreground">No seat assigned.</li>
        )}
      </ul>
      {canWrite && !full && (
        <div className="flex flex-wrap items-end gap-2">
          <div className="space-y-2">
            <Label htmlFor="assign-kind">Assign to</Label>
            <NativeSelect
              id="assign-kind"
              value={target}
              onChange={(event) => {
                setTarget(event.target.value as "asset" | "person")
                setChoice("")
              }}
            >
              <option value="asset">Asset</option>
              <option value="person">Person</option>
            </NativeSelect>
          </div>
          <div className="min-w-56 flex-1">
            <SelectField
              id="assign-target"
              label={target === "asset" ? "Asset" : "Person"}
              value={choice}
              onChange={setChoice}
              options={
                target === "asset"
                  ? options.assets("Choose an asset…")
                  : options.people("Choose a person…")
              }
            />
          </div>
          <LoadingButton
            disabled={!choice}
            loading={assign.isPending}
            onClick={() => assign.mutate(undefined)}
          >
            Assign
          </LoadingButton>
        </div>
      )}
    </div>
  )
}

function RevealKey({ licenseId }: { licenseId: string }) {
  const { showErrorToast } = useCustomToast()
  const [key, setKey] = useState<string | null | undefined>(undefined)
  const reveal = useMutation({
    mutationFn: async () =>
      (await AssetsService.getLicenseKey({ path: { license_id: licenseId } }))
        .data,
    onSuccess: (data) => setKey(data.license_key),
    onError: handleError.bind(showErrorToast),
  })
  if (key !== undefined)
    return (
      <code className="block break-all rounded-md border bg-muted p-2 text-sm">
        {key ?? "No key stored"}
      </code>
    )
  return (
    <LoadingButton
      variant="outline"
      size="sm"
      loading={reveal.isPending}
      onClick={() => reveal.mutate()}
    >
      <Eye /> Reveal key
    </LoadingButton>
  )
}

function LicenseDetail({
  license,
  onClose,
}: {
  license: LicensePublic
  onClose: () => void
}) {
  const { can } = useAuth()
  const covering = useQuery(
    assetsListContractsOptions({ query: { license_id: license.id } }),
  )
  return (
    <DetailPanel
      open
      onOpenChange={(open) => !open && onClose()}
      title={license.name}
      description={[license.product_name, licenseTypes[license.license_type]]
        .filter(Boolean)
        .join(" · ")}
    >
      <dl className="grid grid-cols-2 gap-3 text-sm">
        <div>
          <dt className="text-muted-foreground">Expires</dt>
          <dd>
            <DueDate value={license.expires_date} />
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Cost</dt>
          <dd>
            {license.cost != null
              ? formatMoney(license.cost, license.currency)
              : "—"}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Valid from</dt>
          <dd>{formatDate(license.valid_from_date)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Order number</dt>
          <dd>{license.order_number ?? "—"}</dd>
        </div>
      </dl>
      {license.has_key && can("assets:manage") && (
        <RevealKey licenseId={license.id} />
      )}
      {license.notes && (
        <p className="whitespace-pre-wrap text-sm">{license.notes}</p>
      )}
      <h3 className="font-medium">Seats</h3>
      <Assignments license={license} canWrite={can("assets:write")} />
      <CustomFieldsSection entity="license" values={license.extra_fields} />
      <h3 className="font-medium">Documents</h3>
      <DocumentList
        target="license"
        targetId={license.id}
        canWrite={can("assets:write")}
      />
      {covering.data && covering.data.count > 0 && (
        <>
          <h3 className="font-medium">Contracts</h3>
          <ul className="list-disc pl-5 text-sm">
            {covering.data.data.map((contract) => (
              <li key={contract.id}>
                {contract.name}
                {contract.company_name ? ` (${contract.company_name})` : ""}
              </li>
            ))}
          </ul>
        </>
      )}
    </DetailPanel>
  )
}

const PAGE_SIZE = 50

/** Licenses of one asset or person (asset detail page). */
export function AssignedLicenses({ assetId }: { assetId: string }) {
  const licenses = useQuery(
    assetsListLicensesOptions({ query: { asset_id: assetId, limit: 200 } }),
  )
  if (!licenses.data?.count)
    return (
      <p className="text-sm text-muted-foreground">No licenses assigned.</p>
    )
  return (
    <ul className="space-y-1 text-sm">
      {licenses.data.data.map((license) => (
        <li key={license.id} className="flex flex-wrap items-center gap-2">
          <KeyRound
            className="size-4 text-muted-foreground"
            aria-hidden="true"
          />
          {license.name}
          {license.expires_date && (
            <span className="text-muted-foreground">
              <DueDate value={license.expires_date} />
            </span>
          )}
        </li>
      ))}
    </ul>
  )
}

export function LicensesPanel() {
  const { can } = useAuth()
  const confirm = useConfirm()
  const [search, setSearch] = useState("")
  const [page, setPage] = useState(0)
  const [editing, setEditing] = useState<{ license?: LicensePublic } | null>(
    null,
  )
  const [open, setOpen] = useState<LicensePublic | null>(null)
  const [products, setProducts] = useState(false)
  const licenses = useQuery(
    assetsListLicensesOptions({
      query: {
        q: search.trim() || undefined,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
    }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteLicense({ path: { license_id: id } }),
    "License deleted",
  )
  const canWrite = can("assets:write")
  const current = open
    ? (licenses.data?.data.find((item) => item.id === open.id) ?? open)
    : null
  const columns: DataTableColumn<LicensePublic>[] = [
    {
      header: "License",
      cell: ({ row }) => (
        <button
          type="button"
          className="text-left"
          onClick={() => setOpen(row.original)}
        >
          <span className="font-medium underline-offset-4 hover:underline">
            {row.original.name}
          </span>
          {row.original.product_name && (
            <span className="block text-xs text-muted-foreground">
              {row.original.product_name}
            </span>
          )}
        </button>
      ),
    },
    {
      header: "Type",
      cell: ({ row }) => licenseTypes[row.original.license_type],
    },
    {
      header: "Seats",
      cell: ({ row }) => {
        const { used_seats: used, seats } = row.original
        return (
          <Badge
            variant={seats != null && used >= seats ? "warning" : "secondary"}
          >
            {used} / {seats ?? "∞"}
          </Badge>
        )
      },
    },
    {
      header: "Expires",
      cell: ({ row }) => <DueDate value={row.original.expires_date} />,
    },
    {
      header: "Key",
      cell: ({ row }) =>
        row.original.has_key ? (
          <KeyRound className="size-4" aria-label="Key stored" />
        ) : null,
    },
    {
      id: "actions",
      header: () => <span className="sr-only">Actions</span>,
      cell: ({ row }) => (
        <RowActionsMenu
          label={`Actions for ${row.original.name}`}
          actions={[
            {
              label: "Open",
              icon: <Eye />,
              onSelect: () => setOpen(row.original),
            },
            {
              label: "Edit",
              icon: <Pencil />,
              onSelect: () => setEditing({ license: row.original }),
              hidden: !canWrite,
            },
            {
              label: "Delete",
              icon: <Trash2 />,
              destructive: true,
              hidden: !can("assets:manage"),
              onSelect: async () => {
                if (
                  await confirm({
                    title: `Delete ${row.original.name}?`,
                    description:
                      "Its seat assignments and documents attached only to it are deleted too.",
                    confirmLabel: "Delete",
                    destructive: true,
                  })
                )
                  remove.mutate(row.original.id)
              },
            },
          ]}
        />
      ),
    },
  ]
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <Label htmlFor="license-search">Search</Label>
          <Input
            id="license-search"
            type="search"
            value={search}
            placeholder="License or product"
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(0)
            }}
          />
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setProducts(true)}>
            <Package /> Products
          </Button>
          {canWrite && (
            <Button onClick={() => setEditing({})}>
              <Plus /> New license
            </Button>
          )}
        </div>
      </div>
      <QueryState
        pending={licenses.isPending}
        error={licenses.isError}
        loadingMessage="Loading licenses…"
        errorMessage="Could not load licenses."
        onRetry={() => void licenses.refetch()}
        skeleton="table"
      />
      {licenses.data &&
        (licenses.data.count === 0 && !search ? (
          <EmptyState
            icon={KeyRound}
            title="No licenses yet"
            description="Track software licenses, their seats, keys and expiry dates."
          />
        ) : (
          <>
            <DataTable
              columns={columns}
              data={licenses.data.data}
              manualPagination
              emptyMessage="No license matches the search."
            />
            <Pager
              page={page}
              onPageChange={setPage}
              count={licenses.data.count}
              pageSize={PAGE_SIZE}
              noun="licenses"
              hideWhenSinglePage
              busy={licenses.isFetching}
            />
          </>
        ))}
      {editing && (
        <LicenseDialog
          license={editing.license}
          onClose={() => setEditing(null)}
        />
      )}
      {current && (
        <LicenseDetail license={current} onClose={() => setOpen(null)} />
      )}
      {products && <ProductsDialog onClose={() => setProducts(false)} />}
    </div>
  )
}
