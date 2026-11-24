import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery } from "@tanstack/react-query"
import { Eye, FileSignature, Pencil, Plus, Trash2 } from "lucide-react"
import { useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import {
  AssetsService,
  type ContractItemPublic,
  type ContractPublic,
} from "@/client"
import {
  assetsListContractsOptions,
  assetsListLicensesOptions,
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
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import { type ExtraFields, useAssetMutation, useFieldSet } from "./common"
import { DocumentList } from "./Documents"
import { EditDialog } from "./EditDialog"
import {
  CustomFieldsSection,
  ExtraFieldsInputs,
  pickDefined,
  usePrefilledDefaults,
} from "./ExtraFields"
import { DueDate, formatDate } from "./Licenses"
import { SelectField, usePickerOptions } from "./Pickers"

type Kind = ContractPublic["kind"]
type Status = ContractPublic["status"]
type ItemKind = ContractItemPublic["kind"]
type Period = ContractItemPublic["billing_period"]

export const contractKinds: Record<Kind, string> = {
  maintenance: "Maintenance",
  support: "Support",
  warranty_extension: "Warranty extension",
  leasing: "Leasing",
  rental: "Rental",
  subscription: "Subscription",
  hosting: "Hosting",
  service: "Service",
  other: "Other",
}
const contractStatuses: Record<Status, string> = {
  draft: "Draft",
  active: "Active",
  terminated: "Terminated",
  expired: "Expired",
}
const statusVariant = (status: Status) =>
  (
    ({
      draft: "secondary",
      active: "success",
      terminated: "warning",
      expired: "secondary",
    }) as const
  )[status]
const itemKinds: Record<ItemKind, string> = {
  base: "Base price",
  addon: "Add-on",
  ip: "IP addresses",
  storage: "Storage",
  traffic: "Traffic",
  license: "License",
  support: "Support",
  setup: "Setup fee",
  other: "Other",
}
const periods: Record<Period, string> = {
  once: "once",
  monthly: "per month",
  quarterly: "per quarter",
  yearly: "per year",
  usage: "by usage",
}

const contractSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(255),
  contract_number: z.string().trim().max(64),
  kind: z.enum(Object.keys(contractKinds) as [Kind, ...Kind[]]),
  status: z.enum(["draft", "active", "terminated", "expired"]),
  company_id: z.string(),
  contact_person_id: z.string(),
  owner_person_id: z.string(),
  start_date: z.string(),
  end_date: z.string(),
  notice_period_days: z.string().regex(/^(\d{1,4})?$/, "Days, e.g. 30"),
  auto_renew: z.boolean(),
  renewal_months: z.string().regex(/^(\d{1,3})?$/, "Months, e.g. 12"),
  terminated_date: z.string(),
  currency: z.string().regex(/^[A-Za-z]{3}$/, "e.g. EUR"),
  customer_reference: z.string().trim().max(64),
  service_level: z.string().max(10000),
  notes: z.string().max(10000),
  extra_fields: z.record(z.string(), z.unknown()),
})
type ContractValues = z.infer<typeof contractSchema>

const orNull = (value: string) => value.trim() || null

function ContractDialog({
  contract,
  onClose,
}: {
  contract?: ContractPublic
  onClose: () => void
}) {
  const options = usePickerOptions()
  const definitions = useFieldSet("contract")
  const form = useForm<ContractValues>({
    resolver: zodResolver(contractSchema),
    defaultValues: {
      name: contract?.name ?? "",
      contract_number: contract?.contract_number ?? "",
      kind: contract?.kind ?? "other",
      status: contract?.status ?? "active",
      company_id: contract?.company_id ?? "",
      contact_person_id: contract?.contact_person_id ?? "",
      owner_person_id: contract?.owner_person_id ?? "",
      start_date: contract?.start_date ?? "",
      end_date: contract?.end_date ?? "",
      notice_period_days: contract?.notice_period_days?.toString() ?? "",
      auto_renew: contract?.auto_renew ?? false,
      renewal_months: contract?.renewal_months?.toString() ?? "",
      terminated_date: contract?.terminated_date ?? "",
      currency: contract?.currency ?? "EUR",
      customer_reference: contract?.customer_reference ?? "",
      service_level: contract?.service_level ?? "",
      notes: contract?.notes ?? "",
      extra_fields: contract?.extra_fields ?? {},
    },
  })
  usePrefilledDefaults(
    definitions,
    undefined,
    () => form.getValues("extra_fields") as ExtraFields,
    (values) => form.setValue("extra_fields", values),
  )
  const save = useAssetMutation(
    async (values: ContractValues) => {
      const body = {
        name: values.name,
        contract_number: orNull(values.contract_number),
        kind: values.kind,
        status: values.status,
        company_id: values.company_id || null,
        contact_person_id: values.contact_person_id || null,
        owner_person_id: values.owner_person_id || null,
        start_date: values.start_date || null,
        end_date: values.end_date || null,
        notice_period_days: values.notice_period_days
          ? Number(values.notice_period_days)
          : null,
        auto_renew: values.auto_renew,
        renewal_months: values.renewal_months
          ? Number(values.renewal_months)
          : null,
        terminated_date: values.terminated_date || null,
        currency: values.currency.toUpperCase(),
        customer_reference: orNull(values.customer_reference),
        service_level: orNull(values.service_level),
        notes: orNull(values.notes),
        extra_fields: pickDefined(definitions, values.extra_fields),
      }
      return contract
        ? AssetsService.updateContract({
            path: { contract_id: contract.id },
            body,
          })
        : AssetsService.createContract({ body })
    },
    contract ? "Contract saved" : "Contract created",
    onClose,
  )
  const autoRenew = form.watch("auto_renew")
  return (
    <EditDialog
      wide
      title={contract ? `Edit ${contract.name}` : "New contract"}
      description="Costs come from the contract lines (as on the invoice); add them after saving."
      pending={save.isPending}
      submitLabel={contract ? "Save" : "Create contract"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField form={form} name="name" label="Name" maxLength={255} />
        <TextField
          form={form}
          name="contract_number"
          label="Contract number"
          maxLength={64}
        />
        <div className="space-y-2">
          <Label htmlFor="contract-kind">Kind</Label>
          <NativeSelect id="contract-kind" {...form.register("kind")}>
            {Object.entries(contractKinds).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-2">
          <Label htmlFor="contract-status">Status</Label>
          <NativeSelect id="contract-status" {...form.register("status")}>
            {Object.entries(contractStatuses).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <Controller
          control={form.control}
          name="company_id"
          render={({ field }) => (
            <SelectField
              id="contract-company"
              label="Contract partner"
              value={field.value}
              onChange={field.onChange}
              options={options.companies("None")}
            />
          )}
        />
        <Controller
          control={form.control}
          name="contact_person_id"
          render={({ field }) => (
            <SelectField
              id="contract-contact"
              label="Contact at the partner"
              value={field.value}
              onChange={field.onChange}
              options={options.people("Nobody")}
            />
          )}
        />
        <Controller
          control={form.control}
          name="owner_person_id"
          render={({ field }) => (
            <SelectField
              id="contract-owner"
              label="Responsible (internal)"
              value={field.value}
              onChange={field.onChange}
              options={options.people("Nobody")}
            />
          )}
        />
        <TextField
          form={form}
          name="customer_reference"
          label="Order / reference"
          maxLength={64}
        />
        <TextField form={form} name="start_date" label="Start" type="date" />
        <TextField
          form={form}
          name="end_date"
          label="End"
          type="date"
          description="Empty for open-ended contracts."
        />
        <TextField
          form={form}
          name="notice_period_days"
          label="Notice period (days)"
          inputMode="numeric"
        />
        <TextField form={form} name="currency" label="Currency" maxLength={3} />
        <CheckboxField
          form={form}
          name="auto_renew"
          label="Renews automatically"
          description="The running term is rolled forward from the end date."
        />
        {autoRenew && (
          <TextField
            form={form}
            name="renewal_months"
            label="Renews by (months)"
            inputMode="numeric"
          />
        )}
        <TextField
          form={form}
          name="terminated_date"
          label="Notice given on"
          type="date"
        />
      </div>
      <TextField
        form={form}
        name="service_level"
        label="Service level"
        multiline
        rows={2}
        description="Response times or scope, as text."
      />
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

const itemSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(255),
  kind: z.enum(Object.keys(itemKinds) as [ItemKind, ...ItemKind[]]),
  quantity: z.string().regex(/^\d{1,9}([.,]\d{1,3})?$/, "e.g. 1 or 2.5"),
  unit: z.string().trim().max(16),
  unit_price: z
    .string()
    .regex(/^(\d{1,8}([.,]\d{1,4})?)?$/, "Up to four decimals"),
  billing_period: z.enum(["once", "monthly", "quarterly", "yearly", "usage"]),
  start_date: z.string(),
  end_date: z.string(),
  capacity: z.string().regex(/^(\d{1,9}([.,]\d{1,3})?)?$/, "Number or empty"),
  target: z.string(),
  note: z.string().trim().max(255),
})
type ItemValues = z.infer<typeof itemSchema>
const decimal = (value: string) => (value ? value.replace(",", ".") : null)

function ItemDialog({
  contract,
  item,
  onClose,
}: {
  contract: ContractPublic
  item?: ContractItemPublic
  onClose: () => void
}) {
  const options = usePickerOptions({ withServices: true })
  const licenses = useQuery(
    assetsListLicensesOptions({ query: { limit: 200 } }),
  )
  const form = useForm<ItemValues>({
    resolver: zodResolver(itemSchema),
    defaultValues: {
      name: item?.name ?? "",
      kind: item?.kind ?? "base",
      quantity: item?.quantity.toString() ?? "1",
      unit: item?.unit ?? "",
      unit_price: item?.unit_price?.toString() ?? "",
      billing_period: item?.billing_period ?? "monthly",
      start_date: item?.start_date ?? "",
      end_date: item?.end_date ?? "",
      capacity: item?.capacity?.toString() ?? "",
      target: item?.asset_id
        ? `asset:${item.asset_id}`
        : item?.license_id
          ? `license:${item.license_id}`
          : item?.service_id
            ? `service:${item.service_id}`
            : "",
      note: item?.note ?? "",
    },
  })
  const save = useAssetMutation(
    async (values: ItemValues) => {
      const [kind, id] = values.target.split(":")
      const body = {
        name: values.name,
        kind: values.kind,
        quantity: decimal(values.quantity) ?? "1",
        unit: values.unit || null,
        unit_price: decimal(values.unit_price),
        billing_period: values.billing_period,
        start_date: values.start_date || null,
        end_date: values.end_date || null,
        capacity: decimal(values.capacity),
        asset_id: kind === "asset" ? id : null,
        license_id: kind === "license" ? id : null,
        service_id: kind === "service" ? id : null,
        note: values.note || null,
        sort_order: item?.sort_order ?? contract.items.length,
        external_id: item?.external_id ?? null,
      }
      return item
        ? AssetsService.updateContractItem({
            path: { contract_id: contract.id, item_id: item.id },
            body,
          })
        : AssetsService.createContractItem({
            path: { contract_id: contract.id },
            body,
          })
    },
    item ? "Line saved" : "Line added",
    onClose,
  )
  return (
    <EditDialog
      title={item ? `Edit ${item.name}` : `New line in ${contract.name}`}
      description="Net price per unit and billing period, e.g. 3 additional IPv4 addresses at 1.70 per month."
      pending={save.isPending}
      submitLabel={item ? "Save" : "Add line"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField
          form={form}
          name="name"
          label="Name (as on the invoice)"
          maxLength={255}
        />
        <div className="space-y-2">
          <Label htmlFor="item-kind">Kind</Label>
          <NativeSelect id="item-kind" {...form.register("kind")}>
            {Object.entries(itemKinds).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <TextField
          form={form}
          name="quantity"
          label="Quantity"
          inputMode="decimal"
        />
        <TextField
          form={form}
          name="unit"
          label="Unit"
          maxLength={16}
          placeholder="pcs, IP, TB"
        />
        <TextField
          form={form}
          name="unit_price"
          label={`Unit price (net, ${contract.currency})`}
          inputMode="decimal"
          placeholder="Included"
        />
        <div className="space-y-2">
          <Label htmlFor="item-period">Billing</Label>
          <NativeSelect id="item-period" {...form.register("billing_period")}>
            {Object.entries(periods).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <TextField
          form={form}
          name="start_date"
          label="Booked from"
          type="date"
        />
        <TextField
          form={form}
          name="end_date"
          label="Cancelled to"
          type="date"
        />
        <TextField
          form={form}
          name="capacity"
          label="Capacity"
          inputMode="decimal"
          description="Quota of this line, e.g. 1000 (with unit GB)."
        />
        <Controller
          control={form.control}
          name="target"
          render={({ field }) => (
            <SelectField
              id="item-target"
              label="Covers"
              value={field.value}
              onChange={field.onChange}
              options={[
                ...options.assets("Nothing specific").map((option) => ({
                  ...option,
                  value: option.value ? `asset:${option.value}` : "",
                })),
                ...(licenses.data?.data ?? []).map((license) => ({
                  value: `license:${license.id}`,
                  label: license.name,
                  description: "License",
                })),
                ...options
                  .services("")
                  .slice(1)
                  .map((option) => ({
                    ...option,
                    value: `service:${option.value}`,
                    description: "Service",
                  })),
              ]}
            />
          )}
        />
      </div>
      <TextField form={form} name="note" label="Note" maxLength={255} />
    </EditDialog>
  )
}

function ContractDetail({
  contract,
  onClose,
}: {
  contract: ContractPublic
  onClose: () => void
}) {
  const { can } = useAuth()
  const confirm = useConfirm()
  const [item, setItem] = useState<{ item?: ContractItemPublic } | null>(null)
  const remove = useAssetMutation(
    (id: string) =>
      AssetsService.deleteContractItem({
        path: { contract_id: contract.id, item_id: id },
      }),
    "Line removed",
  )
  const canWrite = can("assets:write")
  const money = (value: number | null | undefined) =>
    formatMoney(value ?? null, contract.currency)
  return (
    <DetailPanel
      open
      onOpenChange={(value) => !value && !item && onClose()}
      title={contract.name}
      description={[
        contractKinds[contract.kind],
        contract.company_name,
        contract.contract_number,
      ]
        .filter(Boolean)
        .join(" · ")}
    >
      <dl className="grid grid-cols-2 gap-3 text-sm">
        <div>
          <dt className="text-muted-foreground">Status</dt>
          <dd>
            <Badge variant={statusVariant(contract.status)}>
              {contractStatuses[contract.status]}
            </Badge>
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Term</dt>
          <dd>
            {formatDate(contract.start_date)} –{" "}
            {formatDate(contract.current_end_date)}
            {contract.auto_renew && contract.renewal_months
              ? ` (renews by ${contract.renewal_months} months)`
              : ""}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Notice by</dt>
          <dd>
            <DueDate value={contract.notice_date ?? null} />
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Costs (net)</dt>
          <dd>
            {money(contract.monthly_cost)} / month ·{" "}
            {money(contract.yearly_cost)} / year
            {contract.one_time_cost
              ? ` · ${money(contract.one_time_cost)} once`
              : ""}
          </dd>
        </div>
      </dl>
      {contract.service_level && (
        <p className="whitespace-pre-wrap text-sm">{contract.service_level}</p>
      )}
      <h3 className="font-medium">Lines</h3>
      {contract.items.length ? (
        <ul className="divide-y rounded-md border text-sm">
          {contract.items.map((line) => (
            <li
              key={line.id}
              className={`flex items-center gap-2 p-2 ${line.active ? "" : "opacity-60"}`}
            >
              <div className="min-w-0 flex-1">
                <div className="font-medium">
                  {line.quantity !== 1 ? `${line.quantity} × ` : ""}
                  {line.name}
                  {!line.active && (
                    <Badge variant="secondary" className="ml-2">
                      inactive
                    </Badge>
                  )}
                </div>
                <div className="text-xs text-muted-foreground">
                  {[
                    itemKinds[line.kind],
                    line.unit_price != null
                      ? `${money(line.unit_price)} ${periods[line.billing_period]}`
                      : "included",
                    line.capacity != null
                      ? `${line.capacity} ${line.unit ?? ""}`.trim()
                      : null,
                    line.asset_name ?? line.license_name ?? line.service_name,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </div>
              {line.monthly_cost != null && (
                <span className="tabular-nums">{money(line.monthly_cost)}</span>
              )}
              <RowActionsMenu
                label={`Actions for ${line.name}`}
                actions={[
                  {
                    label: "Edit",
                    icon: <Pencil />,
                    onSelect: () => setItem({ item: line }),
                    hidden: !canWrite,
                  },
                  {
                    label: "Remove",
                    icon: <Trash2 />,
                    destructive: true,
                    hidden: !canWrite,
                    onSelect: async () => {
                      if (
                        await confirm({
                          title: `Remove ${line.name}?`,
                          confirmLabel: "Remove",
                          destructive: true,
                        })
                      )
                        remove.mutate(line.id)
                    },
                  },
                ]}
              />
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No lines yet.</p>
      )}
      {canWrite && (
        <Button size="sm" variant="outline" onClick={() => setItem({})}>
          <Plus /> Add line
        </Button>
      )}
      <CustomFieldsSection entity="contract" values={contract.extra_fields} />
      <h3 className="font-medium">Documents</h3>
      <DocumentList
        target="contract"
        targetId={contract.id}
        canWrite={canWrite}
      />
      {item && (
        <ItemDialog
          contract={contract}
          item={item.item}
          onClose={() => setItem(null)}
        />
      )}
    </DetailPanel>
  )
}

/** Contracts with a line covering this asset or service. */
export function CoveringContracts({
  assetId,
  serviceId,
}: {
  assetId?: string
  serviceId?: string
}) {
  const contracts = useQuery(
    assetsListContractsOptions({
      query: { asset_id: assetId, service_id: serviceId, limit: 200 },
    }),
  )
  if (!contracts.data?.count)
    return (
      <p className="text-sm text-muted-foreground">
        No contract covers this {serviceId ? "service" : "asset"}.
      </p>
    )
  return (
    <ul className="space-y-1 text-sm">
      {contracts.data.data.map((contract) => (
        <li key={contract.id} className="flex flex-wrap items-center gap-2">
          <FileSignature
            className="size-4 text-muted-foreground"
            aria-hidden="true"
          />
          {contract.name}
          {contract.company_name && (
            <span className="text-muted-foreground">
              {contract.company_name}
            </span>
          )}
          {contract.notice_date && (
            <span className="text-muted-foreground">
              notice by <DueDate value={contract.notice_date} />
            </span>
          )}
        </li>
      ))}
    </ul>
  )
}

const PAGE_SIZE = 50

export function ContractsPanel() {
  const { can } = useAuth()
  const confirm = useConfirm()
  const [search, setSearch] = useState("")
  const [status, setStatus] = useState<Status | "">("")
  const [page, setPage] = useState(0)
  const [editing, setEditing] = useState<{ contract?: ContractPublic } | null>(
    null,
  )
  const [openId, setOpenId] = useState<string | null>(null)
  const contracts = useQuery(
    assetsListContractsOptions({
      query: {
        q: search.trim() || undefined,
        status: status || undefined,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
    }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteContract({ path: { contract_id: id } }),
    "Contract deleted",
  )
  const canWrite = can("assets:write")
  const open = contracts.data?.data.find((item) => item.id === openId)
  const columns: DataTableColumn<ContractPublic>[] = [
    {
      header: "Contract",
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
            {[contractKinds[row.original.kind], row.original.company_name]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </button>
      ),
    },
    {
      header: "Status",
      cell: ({ row }) => (
        <Badge variant={statusVariant(row.original.status)}>
          {contractStatuses[row.original.status]}
        </Badge>
      ),
    },
    {
      header: "Ends",
      cell: ({ row }) => (
        <DueDate value={row.original.current_end_date ?? null} />
      ),
    },
    {
      header: "Notice by",
      cell: ({ row }) => <DueDate value={row.original.notice_date ?? null} />,
    },
    {
      header: "Per month",
      cell: ({ row }) => (
        <span className="tabular-nums">
          {formatMoney(row.original.monthly_cost, row.original.currency)}
        </span>
      ),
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
              label: "Edit",
              icon: <Pencil />,
              onSelect: () => setEditing({ contract: row.original }),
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
                      "Its lines and documents attached only to it are deleted too.",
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
  const totals = contracts.data?.data
    .filter((item) => item.status === "active")
    .reduce((sum, item) => sum + item.monthly_cost, 0)
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <Label htmlFor="contract-search">Search</Label>
          <Input
            id="contract-search"
            type="search"
            value={search}
            placeholder="Name or number"
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(0)
            }}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="contract-filter-status">Status</Label>
          <NativeSelect
            id="contract-filter-status"
            value={status}
            onChange={(event) => {
              setStatus(event.target.value as Status | "")
              setPage(0)
            }}
          >
            <option value="">All statuses</option>
            {Object.entries(contractStatuses).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        {totals != null && totals > 0 && (
          <p className="pb-2 text-sm text-muted-foreground">
            Active on this page:{" "}
            {formatMoney(totals, contracts.data?.data[0]?.currency)} per month
            (net)
          </p>
        )}
        {canWrite && (
          <Button className="ml-auto" onClick={() => setEditing({})}>
            <Plus /> New contract
          </Button>
        )}
      </div>
      <QueryState
        pending={contracts.isPending}
        error={contracts.isError}
        loadingMessage="Loading contracts…"
        errorMessage="Could not load contracts."
        onRetry={() => void contracts.refetch()}
        skeleton="table"
      />
      {contracts.data &&
        (contracts.data.count === 0 && !search && !status ? (
          <EmptyState
            icon={FileSignature}
            title="No contracts yet"
            description="Maintenance, support, leasing and hosting contracts with their lines, costs and notice deadlines."
          />
        ) : (
          <>
            <DataTable
              columns={columns}
              data={contracts.data.data}
              manualPagination
              emptyMessage="No contract matches the filter."
            />
            <Pager
              page={page}
              onPageChange={setPage}
              count={contracts.data.count}
              pageSize={PAGE_SIZE}
              noun="contracts"
              hideWhenSinglePage
              busy={contracts.isFetching}
            />
          </>
        ))}
      {editing && (
        <ContractDialog
          contract={editing.contract}
          onClose={() => setEditing(null)}
        />
      )}
      {open && (
        <ContractDetail contract={open} onClose={() => setOpenId(null)} />
      )}
    </div>
  )
}
