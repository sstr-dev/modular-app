import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery } from "@tanstack/react-query"
import {
  Building2,
  ExternalLink,
  Eye,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react"
import { useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import { AssetsService, type CompanyPublic } from "@/client"
import { assetsListCompaniesOptions } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { EmptyState } from "@/components/Common/EmptyState"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import {
  companyRoles,
  type ExtraFields,
  useAssetMutation,
  useFieldSet,
} from "./common"
import { EditDialog } from "./EditDialog"
import { ExportMenu } from "./ExportMenu"
import {
  ExtraFieldsInputs,
  pickDefined,
  usePrefilledDefaults,
} from "./ExtraFields"
import { ImageSource } from "./ImageSource"
import { prepareImage } from "./imageFiles"
import { CompanyDetail } from "./MasterDetails"
import { MasterImportButton } from "./StructuredImport"
import { CompanyLogo } from "./Thumbs"

type Role = keyof typeof companyRoles
const text = (max: number) => z.string().trim().max(max)
const schema = z.object({
  name: z.string().trim().min(1, "Name is required").max(128),
  roles: z.array(z.enum(["manufacturer", "supplier", "service_provider"])),
  website: text(255),
  support_url: text(255),
  support_email: z.union([z.literal(""), z.email("Enter a valid email")]),
  support_phone: text(64),
  customer_number: text(64),
  notes: text(10000),
  active: z.boolean(),
  extra_fields: z.record(z.string(), z.unknown()),
})
type Values = z.infer<typeof schema>

/** Upload or remove the logo of an existing company (saved immediately). */
function LogoField({ company }: { company: CompanyPublic }) {
  const [hasLogo, setHasLogo] = useState(company.has_logo)
  const upload = useAssetMutation(
    async (file: File) => {
      const prepared = await prepareImage(file, 256)
      return AssetsService.uploadLogo({
        path: { company_id: company.id },
        body: { file: prepared.image },
      })
    },
    "Logo saved",
    () => setHasLogo(true),
  )
  const remove = useAssetMutation(
    () => AssetsService.deleteLogo({ path: { company_id: company.id } }),
    "Logo removed",
    () => setHasLogo(false),
  )
  return (
    <div className="flex flex-wrap items-center gap-3">
      <CompanyLogo
        companyId={company.id}
        hasLogo={hasLogo}
        className="size-12"
      />
      <ImageSource
        label={hasLogo ? "Replace logo" : "Upload logo"}
        pending={upload.isPending}
        onFiles={([file]) => file && upload.mutate(file)}
      >
        {hasLogo && (
          <LoadingButton
            type="button"
            variant="ghost"
            size="sm"
            loading={remove.isPending}
            onClick={() => remove.mutate(undefined)}
          >
            Remove logo
          </LoadingButton>
        )}
      </ImageSource>
    </div>
  )
}

function CompanyDialog({
  company,
  onClose,
}: {
  company?: CompanyPublic
  onClose: () => void
}) {
  const definitions = useFieldSet("company")
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: company?.name ?? "",
      roles: (company?.roles as Role[]) ?? [],
      website: company?.website ?? "",
      support_url: company?.support_url ?? "",
      support_email: company?.support_email ?? "",
      support_phone: company?.support_phone ?? "",
      customer_number: company?.customer_number ?? "",
      notes: company?.notes ?? "",
      active: company?.active ?? true,
      extra_fields: company?.extra_fields ?? {},
    },
  })
  usePrefilledDefaults(
    definitions,
    undefined,
    () => form.getValues("extra_fields") as ExtraFields,
    (values) => form.setValue("extra_fields", values),
  )
  const save = useAssetMutation(
    async (values: Values) => {
      const body = {
        ...values,
        website: values.website || null,
        support_url: values.support_url || null,
        support_email: values.support_email || null,
        support_phone: values.support_phone || null,
        customer_number: values.customer_number || null,
        notes: values.notes || null,
        extra_fields: pickDefined(definitions, values.extra_fields),
      }
      return company
        ? AssetsService.updateCompany({
            path: { company_id: company.id },
            body,
          })
        : AssetsService.createCompany({ body })
    },
    company ? "Company saved" : "Company created",
    onClose,
  )
  return (
    <EditDialog
      title={company ? `Edit ${company.name}` : "New company"}
      description="Manufacturers, suppliers and service providers with support contacts."
      pending={save.isPending}
      submitLabel={company ? "Save" : "Create company"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <TextField form={form} name="name" label="Name" maxLength={128} />
      {company && <LogoField company={company} />}
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Roles</legend>
        <Controller
          control={form.control}
          name="roles"
          render={({ field }) => (
            <div className="flex flex-wrap gap-4">
              {Object.entries(companyRoles).map(([role, label]) => (
                <div key={role} className="flex items-center gap-2">
                  <Checkbox
                    id={`company-role-${role}`}
                    checked={field.value.includes(role as Role)}
                    onCheckedChange={(checked) =>
                      field.onChange(
                        checked
                          ? [...field.value, role]
                          : field.value.filter((item) => item !== role),
                      )
                    }
                  />
                  <Label
                    htmlFor={`company-role-${role}`}
                    className="font-normal"
                  >
                    {label}
                  </Label>
                </div>
              ))}
            </div>
          )}
        />
      </fieldset>
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField form={form} name="website" label="Website" type="url" />
        <TextField
          form={form}
          name="support_url"
          label="Support / warranty portal"
          type="url"
        />
        <TextField
          form={form}
          name="support_email"
          label="Support email"
          type="email"
        />
        <TextField
          form={form}
          name="support_phone"
          label="Support phone"
          type="tel"
          maxLength={64}
        />
        <TextField
          form={form}
          name="customer_number"
          label="Customer number"
          maxLength={64}
          description="Your number with this company."
        />
      </div>
      <TextField form={form} name="notes" label="Notes" multiline rows={2} />
      <CheckboxField form={form} name="active" label="Active" />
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

const PAGE_SIZE = 50

export function CompaniesPanel() {
  const { can } = useAuth()
  const confirm = useConfirm()
  const [search, setSearch] = useState("")
  const [role, setRole] = useState<Role | "">("")
  const [page, setPage] = useState(0)
  const [dialog, setDialog] = useState<{ company?: CompanyPublic } | null>(null)
  const [openId, setOpenId] = useState<string | null>(null)
  const companies = useQuery(
    assetsListCompaniesOptions({
      query: {
        q: search.trim() || undefined,
        role: role || undefined,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
    }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteCompany({ path: { company_id: id } }),
    "Company deleted",
  )
  const canWrite = can("assets:write")
  const openCompany = companies.data?.data.find((item) => item.id === openId)
  const columns: DataTableColumn<CompanyPublic>[] = [
    {
      header: "Name",
      cell: ({ row }) => (
        <div>
          <span className="inline-flex items-center gap-2">
            <CompanyLogo
              companyId={row.original.id}
              hasLogo={row.original.has_logo}
            />
            <button
              type="button"
              className="text-left font-medium underline-offset-4 hover:underline"
              onClick={() => setOpenId(row.original.id)}
            >
              {row.original.name}
            </button>
          </span>
          {!row.original.active && (
            <Badge variant="secondary" className="ml-2">
              inactive
            </Badge>
          )}
        </div>
      ),
    },
    {
      header: "Roles",
      cell: ({ row }) => (
        <div className="flex flex-wrap gap-1">
          {row.original.roles.map((item) => (
            <Badge key={item} variant="outline">
              {companyRoles[item as Role] ?? item}
            </Badge>
          ))}
        </div>
      ),
    },
    {
      header: "Support",
      cell: ({ row }) => {
        const company = row.original
        return (
          <div className="space-y-0.5 text-sm">
            {company.support_url && (
              <a
                href={company.support_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 underline-offset-4 hover:underline"
              >
                Portal <ExternalLink className="size-3" aria-hidden="true" />
              </a>
            )}
            {company.support_email && (
              <div>
                <a
                  href={`mailto:${company.support_email}`}
                  className="underline-offset-4 hover:underline"
                >
                  {company.support_email}
                </a>
              </div>
            )}
            {company.support_phone && <div>{company.support_phone}</div>}
          </div>
        )
      },
    },
    { header: "Customer no.", accessorKey: "customer_number" },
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
              onSelect: () => setDialog({ company: row.original }),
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
                      "Only companies no model, asset, person or location refers to can be deleted. Set it inactive otherwise.",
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
          <Label htmlFor="company-search">Search</Label>
          <Input
            id="company-search"
            type="search"
            value={search}
            placeholder="Name or customer number"
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(0)
            }}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="company-role">Role</Label>
          <NativeSelect
            id="company-role"
            value={role}
            onChange={(event) => {
              setRole(event.target.value as Role | "")
              setPage(0)
            }}
          >
            <option value="">All roles</option>
            {Object.entries(companyRoles).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          <ExportMenu
            name="companies"
            fetch={async (format) =>
              (
                await AssetsService.exportMasterData({
                  path: { entity: "companies" },
                  query: { format },
                  responseType: "blob",
                })
              ).data
            }
          />
          {canWrite && <MasterImportButton entity="companies" />}
          {canWrite && (
            <Button onClick={() => setDialog({})}>
              <Plus /> New company
            </Button>
          )}
        </div>
      </div>
      <QueryState
        pending={companies.isPending}
        error={companies.isError}
        loadingMessage="Loading companies…"
        errorMessage="Could not load companies."
        onRetry={() => void companies.refetch()}
        skeleton="table"
      />
      {companies.data &&
        (companies.data.count === 0 && !search && !role ? (
          <EmptyState
            icon={Building2}
            title="No companies yet"
            description="Add manufacturers, suppliers and service providers."
          />
        ) : (
          <>
            <DataTable
              columns={columns}
              data={companies.data.data}
              manualPagination
              emptyMessage="No company matches the filter."
            />
            <Pager
              page={page}
              onPageChange={setPage}
              count={companies.data.count}
              pageSize={PAGE_SIZE}
              noun="companies"
              hideWhenSinglePage
              busy={companies.isFetching}
            />
          </>
        ))}
      {dialog && (
        <CompanyDialog
          company={dialog.company}
          onClose={() => setDialog(null)}
        />
      )}
      {openCompany && !dialog && (
        <CompanyDetail
          company={openCompany}
          onClose={() => setOpenId(null)}
          onEdit={() => setDialog({ company: openCompany })}
        />
      )}
    </div>
  )
}
