import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery } from "@tanstack/react-query"
import {
  ArrowRightLeft,
  Eye,
  PackageMinus,
  PackagePlus,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react"
import { useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import {
  AssetsService,
  type ConsumablePublic,
  type MovementCreate,
} from "@/client"
import {
  assetsConsumableCategoriesOptions,
  assetsListConsumablesOptions,
  assetsListMovementsOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { DetailPanel } from "@/components/Common/DetailPanel"
import { EmptyState } from "@/components/Common/EmptyState"
import { TextField } from "@/components/Common/FormFields"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import { formatMoney } from "@/components/Printers/Costs/format"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import { formatTimestamp } from "@/utils"
import {
  type ExtraFields,
  locationOptions,
  useAssetLookups,
  useAssetMutation,
  useFieldSet,
} from "./common"
import { DocumentList } from "./Documents"
import { EditDialog } from "./EditDialog"
import {
  CustomFieldsSection,
  ExtraFieldsInputs,
  pickDefined,
  usePrefilledDefaults,
} from "./ExtraFields"
import { SelectField, usePickerOptions } from "./Pickers"
import { ConsumableTransferButtons } from "./StructuredImport"

const CATEGORY_LIST = "consumable-categories"

const itemSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(255),
  category: z.string().trim().max(64),
  manufacturer_id: z.string(),
  part_number: z.string().trim().max(128),
  unit: z.string().trim().min(1, "Unit is required").max(16),
  min_stock: z.string().regex(/^(\d{1,8})?$/, "Whole number or empty"),
  unit_price: z
    .string()
    .regex(/^(\d{1,10}([.,]\d{1,2})?)?$/, "Up to two decimals"),
  currency: z.string().regex(/^([A-Za-z]{3})?$/, "e.g. EUR"),
  supplier_id: z.string(),
  compatible_model_ids: z.array(z.string()),
  notes: z.string().max(10000),
  extra_fields: z.record(z.string(), z.unknown()),
})
type ItemValues = z.infer<typeof itemSchema>

function ConsumableDialog({
  item,
  onClose,
}: {
  item?: ConsumablePublic
  onClose: () => void
}) {
  const options = usePickerOptions()
  const definitions = useFieldSet("consumable_item")
  const categories = useQuery(assetsConsumableCategoriesOptions())
  const form = useForm<ItemValues>({
    resolver: zodResolver(itemSchema),
    defaultValues: {
      name: item?.name ?? "",
      category: item?.category ?? "",
      manufacturer_id: item?.manufacturer_id ?? "",
      part_number: item?.part_number ?? "",
      unit: item?.unit ?? "pcs",
      min_stock: item?.min_stock?.toString() ?? "",
      unit_price: item?.unit_price?.toFixed(2) ?? "",
      currency: item?.currency ?? "",
      supplier_id: item?.supplier_id ?? "",
      compatible_model_ids: item?.compatible_model_ids ?? [],
      notes: item?.notes ?? "",
      extra_fields: item?.extra_fields ?? {},
    },
  })
  usePrefilledDefaults(
    definitions,
    undefined,
    () => form.getValues("extra_fields") as ExtraFields,
    (values) => form.setValue("extra_fields", values),
  )
  const save = useAssetMutation(
    async (values: ItemValues) => {
      const body = {
        name: values.name,
        category: values.category || null,
        manufacturer_id: values.manufacturer_id || null,
        part_number: values.part_number || null,
        unit: values.unit,
        min_stock: values.min_stock ? Number(values.min_stock) : null,
        unit_price: values.unit_price
          ? values.unit_price.replace(",", ".")
          : null,
        currency: values.currency ? values.currency.toUpperCase() : null,
        supplier_id: values.supplier_id || null,
        compatible_model_ids: values.compatible_model_ids,
        notes: values.notes.trim() || null,
        extra_fields: pickDefined(definitions, values.extra_fields),
      }
      return item
        ? AssetsService.updateConsumable({ path: { item_id: item.id }, body })
        : AssetsService.createConsumable({ body })
    },
    item ? "Consumable saved" : "Consumable created",
    onClose,
  )
  return (
    <EditDialog
      wide
      title={item ? `Edit ${item.name}` : "New consumable"}
      description="An article kept in stock, e.g. a toner, a cable type or batteries. Add stock with a receipt afterwards."
      pending={save.isPending}
      submitLabel={item ? "Save" : "Create consumable"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField form={form} name="name" label="Name" maxLength={255} />
        <TextField
          form={form}
          name="category"
          label="Category"
          maxLength={64}
          list={CATEGORY_LIST}
          autoComplete="off"
          placeholder="e.g. toner, cable"
        />
        <datalist id={CATEGORY_LIST}>
          {categories.data?.map((category) => (
            <option key={category} value={category} />
          ))}
        </datalist>
        <Controller
          control={form.control}
          name="manufacturer_id"
          render={({ field }) => (
            <SelectField
              id="consumable-manufacturer"
              label="Manufacturer"
              value={field.value}
              onChange={field.onChange}
              options={options.companies("Unknown")}
            />
          )}
        />
        <TextField
          form={form}
          name="part_number"
          label="Part number"
          maxLength={128}
        />
        <TextField
          form={form}
          name="unit"
          label="Unit"
          maxLength={16}
          placeholder="pcs, m, pack"
        />
        <TextField
          form={form}
          name="min_stock"
          label="Minimum stock"
          inputMode="numeric"
          description="A notification is sent when the total falls below."
        />
        <TextField
          form={form}
          name="unit_price"
          label="Unit price (net)"
          inputMode="decimal"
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
              id="consumable-supplier"
              label="Preferred supplier"
              value={field.value}
              onChange={field.onChange}
              options={options.companies("None")}
            />
          )}
        />
      </div>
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
    </EditDialog>
  )
}

const movementLabels: Record<MovementCreate["kind"], string> = {
  receipt: "Receipt",
  issue: "Issue",
  adjust: "Count correction",
  transfer: "Transfer",
}

function MovementDialog({
  item,
  kind: initial,
  onClose,
}: {
  item: ConsumablePublic
  kind: MovementCreate["kind"]
  onClose: () => void
}) {
  const { locations } = useAssetLookups()
  const options = usePickerOptions()
  const all = locations.data?.data ?? []
  const [kind, setKind] = useState(initial)
  const [location, setLocation] = useState(
    item.stock.find((row) => row.quantity > 0)?.location_id ?? "",
  )
  const [target, setTarget] = useState("")
  const [quantity, setQuantity] = useState(kind === "adjust" ? "" : "1")
  const [person, setPerson] = useState("")
  const [asset, setAsset] = useState("")
  const [note, setNote] = useState("")
  const here =
    item.stock.find((row) => row.location_id === location)?.quantity ?? 0
  const save = useAssetMutation(
    () =>
      AssetsService.bookMovement({
        path: { item_id: item.id },
        body: {
          kind,
          location_id: location,
          quantity: Number(quantity),
          to_location_id: kind === "transfer" ? target || null : null,
          person_id: kind === "issue" ? person || null : null,
          asset_id: kind === "issue" ? asset || null : null,
          note: note.trim() || null,
        },
      }),
    `${movementLabels[kind]} booked`,
    onClose,
  )
  const ready =
    !!location &&
    /^\d+$/.test(quantity) &&
    (kind === "adjust" || Number(quantity) > 0) &&
    (kind !== "transfer" || (!!target && target !== location))
  return (
    <EditDialog
      title={`${item.name}: book stock`}
      description={`At the chosen location: ${here} ${item.unit} in stock.`}
      pending={save.isPending}
      submitLabel="Book"
      onSubmit={() => {
        if (ready) save.mutate(undefined)
      }}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="movement-kind">Booking</Label>
          <NativeSelect
            id="movement-kind"
            value={kind}
            onChange={(event) =>
              setKind(event.target.value as MovementCreate["kind"])
            }
          >
            {Object.entries(movementLabels).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-2">
          <Label htmlFor="movement-quantity">
            {kind === "adjust"
              ? `Counted (${item.unit})`
              : `Quantity (${item.unit})`}
          </Label>
          <Input
            id="movement-quantity"
            inputMode="numeric"
            value={quantity}
            onChange={(event) => setQuantity(event.target.value.trim())}
          />
        </div>
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor="movement-location">
            {kind === "transfer" ? "From" : "Location"}
          </Label>
          <SearchableSelect
            id="movement-location"
            value={location}
            onValueChange={setLocation}
            options={locationOptions(all, "Choose a location…")}
            searchPlaceholder="Search locations…"
          />
        </div>
        {kind === "transfer" && (
          <div className="space-y-2 sm:col-span-2">
            <Label htmlFor="movement-target">To</Label>
            <SearchableSelect
              id="movement-target"
              value={target}
              onValueChange={setTarget}
              options={locationOptions(
                all.filter((entry) => entry.id !== location),
                "Choose a location…",
              )}
              searchPlaceholder="Search locations…"
            />
          </div>
        )}
        {kind === "issue" && (
          <>
            <SelectField
              id="movement-person"
              label="Handed to"
              value={person}
              onChange={setPerson}
              options={options.people("Nobody")}
            />
            <SelectField
              id="movement-asset"
              label="Used in asset"
              value={asset}
              onChange={setAsset}
              options={options.assets("No asset")}
            />
          </>
        )}
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor="movement-note">Note</Label>
          <Input
            id="movement-note"
            value={note}
            maxLength={255}
            onChange={(event) => setNote(event.target.value)}
          />
        </div>
      </div>
    </EditDialog>
  )
}

function ConsumableDetail({
  item,
  onBook,
  onClose,
}: {
  item: ConsumablePublic
  onBook: (kind: MovementCreate["kind"]) => void
  onClose: () => void
}) {
  const { can } = useAuth()
  const [page, setPage] = useState(0)
  const movements = useQuery(
    assetsListMovementsOptions({
      path: { item_id: item.id },
      query: { skip: page * 20, limit: 20 },
    }),
  )
  const canWrite = can("assets:write")
  return (
    <DetailPanel
      open
      onOpenChange={(value) => !value && onClose()}
      title={item.name}
      description={[item.category, item.manufacturer_name, item.part_number]
        .filter(Boolean)
        .join(" · ")}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-lg font-semibold">
          {item.total} {item.unit}
        </span>
        {item.low && (
          <Badge variant="warning">below minimum ({item.min_stock})</Badge>
        )}
        {item.unit_price != null && (
          <span className="text-sm text-muted-foreground">
            {formatMoney(item.unit_price, item.currency)} per {item.unit}
          </span>
        )}
      </div>
      {canWrite && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => onBook("receipt")}>
            <PackagePlus /> Receipt
          </Button>
          <Button size="sm" variant="outline" onClick={() => onBook("issue")}>
            <PackageMinus /> Issue
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => onBook("transfer")}
          >
            <ArrowRightLeft /> Transfer
          </Button>
          <Button size="sm" variant="ghost" onClick={() => onBook("adjust")}>
            Count correction
          </Button>
        </div>
      )}
      <h3 className="font-medium">Stock</h3>
      {item.stock.length ? (
        <ul className="divide-y rounded-md border text-sm">
          {item.stock.map((row) => (
            <li key={row.location_id} className="flex justify-between p-2">
              <span>{row.location_name}</span>
              <span className="tabular-nums">
                {row.quantity} {item.unit}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">Nothing in stock yet.</p>
      )}
      <h3 className="font-medium">History</h3>
      <QueryState
        pending={movements.isPending}
        error={movements.isError}
        loadingMessage="Loading history…"
        errorMessage="Could not load the history."
      />
      <ol className="space-y-2 text-sm">
        {movements.data?.data.map((entry) => (
          <li key={entry.id} className="rounded-md border p-2">
            <div className="flex flex-wrap justify-between gap-2">
              <span className="font-medium">
                {movementLabels[entry.kind]}{" "}
                <span
                  className={
                    entry.quantity_delta < 0 ? "text-danger" : "text-success"
                  }
                >
                  {entry.quantity_delta > 0 ? "+" : ""}
                  {entry.quantity_delta}
                </span>
              </span>
              <span className="text-xs text-muted-foreground">
                {formatTimestamp(entry.occurred_at)}
                {entry.actor_name ? ` · ${entry.actor_name}` : ""}
              </span>
            </div>
            <div className="text-muted-foreground">
              {[
                entry.location_name,
                entry.to_location_name ? `→ ${entry.to_location_name}` : null,
                entry.person_name ? `to ${entry.person_name}` : null,
                entry.asset_name ? `for ${entry.asset_name}` : null,
                entry.note,
              ]
                .filter(Boolean)
                .join(" · ")}
            </div>
          </li>
        ))}
      </ol>
      {movements.data && (
        <Pager
          page={page}
          onPageChange={setPage}
          count={movements.data.count}
          pageSize={20}
          noun="bookings"
          hideWhenSinglePage
        />
      )}
      <CustomFieldsSection
        entity="consumable_item"
        values={item.extra_fields}
      />
      <h3 className="font-medium">Documents</h3>
      <DocumentList
        target="consumable"
        targetId={item.id}
        canWrite={canWrite}
      />
    </DetailPanel>
  )
}

const PAGE_SIZE = 50

export function ConsumablesPanel() {
  const { can } = useAuth()
  const confirm = useConfirm()
  const categories = useQuery(assetsConsumableCategoriesOptions())
  const [search, setSearch] = useState("")
  const [category, setCategory] = useState("")
  const [lowOnly, setLowOnly] = useState(false)
  const [page, setPage] = useState(0)
  const [editing, setEditing] = useState<{ item?: ConsumablePublic } | null>(
    null,
  )
  const [openId, setOpenId] = useState<string | null>(null)
  const [booking, setBooking] = useState<{
    item: ConsumablePublic
    kind: MovementCreate["kind"]
  } | null>(null)
  const items = useQuery(
    assetsListConsumablesOptions({
      query: {
        q: search.trim() || undefined,
        category: category || undefined,
        low: lowOnly || undefined,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
    }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteConsumable({ path: { item_id: id } }),
    "Consumable deleted",
  )
  const canWrite = can("assets:write")
  const open = items.data?.data.find((item) => item.id === openId)
  const columns: DataTableColumn<ConsumablePublic>[] = [
    {
      header: "Article",
      cell: ({ row }) => (
        <button
          type="button"
          className="text-left"
          onClick={() => setOpenId(row.original.id)}
        >
          <span className="font-medium underline-offset-4 hover:underline">
            {row.original.name}
          </span>
          <span className="block text-xs text-muted-foreground">
            {[row.original.manufacturer_name, row.original.part_number]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </button>
      ),
    },
    { header: "Category", cell: ({ row }) => row.original.category ?? "—" },
    {
      header: "Stock",
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-2 tabular-nums">
          {row.original.total} {row.original.unit}
          {row.original.low && <Badge variant="warning">low</Badge>}
        </span>
      ),
    },
    {
      header: "Locations",
      cell: ({ row }) =>
        row.original.stock
          .filter((entry) => entry.quantity > 0)
          .map((entry) => `${entry.location_name} (${entry.quantity})`)
          .join(", ") || "—",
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
              onSelect: () => setOpenId(row.original.id),
            },
            {
              label: "Receipt",
              icon: <PackagePlus />,
              onSelect: () =>
                setBooking({ item: row.original, kind: "receipt" }),
              hidden: !canWrite,
            },
            {
              label: "Issue",
              icon: <PackageMinus />,
              onSelect: () => setBooking({ item: row.original, kind: "issue" }),
              hidden: !canWrite,
            },
            {
              label: "Edit",
              icon: <Pencil />,
              onSelect: () => setEditing({ item: row.original }),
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
                      "Its stock and booking history are deleted too.",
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
          <Label htmlFor="consumable-search">Search</Label>
          <Input
            id="consumable-search"
            type="search"
            value={search}
            placeholder="Name or part number"
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(0)
            }}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="consumable-category">Category</Label>
          <NativeSelect
            id="consumable-category"
            value={category}
            onChange={(event) => {
              setCategory(event.target.value)
              setPage(0)
            }}
          >
            <option value="">All categories</option>
            {categories.data?.map((entry) => (
              <option key={entry} value={entry}>
                {entry}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="flex items-center gap-2 pb-2">
          <Checkbox
            id="consumable-low"
            checked={lowOnly}
            onCheckedChange={(checked) => {
              setLowOnly(checked === true)
              setPage(0)
            }}
          />
          <Label htmlFor="consumable-low" className="font-normal">
            Below minimum only
          </Label>
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          <ConsumableTransferButtons />
          {canWrite && (
            <Button onClick={() => setEditing({})}>
              <Plus /> New consumable
            </Button>
          )}
        </div>
      </div>
      <QueryState
        pending={items.isPending}
        error={items.isError}
        loadingMessage="Loading consumables…"
        errorMessage="Could not load consumables."
        onRetry={() => void items.refetch()}
        skeleton="table"
      />
      {items.data &&
        (items.data.count === 0 && !search && !category && !lowOnly ? (
          <EmptyState
            icon={PackagePlus}
            title="No consumables yet"
            description="Track toner, cables, batteries and other stock per location, with a warning below the minimum."
          />
        ) : (
          <>
            <DataTable
              columns={columns}
              data={items.data.data}
              manualPagination
              emptyMessage="No consumable matches the filter."
            />
            <Pager
              page={page}
              onPageChange={setPage}
              count={items.data.count}
              pageSize={PAGE_SIZE}
              noun="consumables"
              hideWhenSinglePage
              busy={items.isFetching}
            />
          </>
        ))}
      {editing && (
        <ConsumableDialog
          item={editing.item}
          onClose={() => setEditing(null)}
        />
      )}
      {open && !booking && (
        <ConsumableDetail
          item={open}
          onBook={(kind) => setBooking({ item: open, kind })}
          onClose={() => setOpenId(null)}
        />
      )}
      {booking && (
        <MovementDialog
          item={booking.item}
          kind={booking.kind}
          onClose={() => setBooking(null)}
        />
      )}
    </div>
  )
}
