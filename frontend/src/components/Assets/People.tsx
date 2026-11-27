import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery } from "@tanstack/react-query"
import { Eye, Pencil, Plus, Trash2, Users } from "lucide-react"
import { useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import { AssetsService, type PersonPublic } from "@/client"
import {
  assetsListPeopleOptions,
  assetsListUserCandidatesOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { EmptyState } from "@/components/Common/EmptyState"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import useAuth from "@/hooks/useAuth"
import {
  type ExtraFields,
  useAssetLookups,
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
import { PersonDetail } from "./MasterDetails"
import { MasterImportButton } from "./StructuredImport"

const text = (max: number) => z.string().trim().max(max)
const schema = z.object({
  display_name: z.string().trim().min(1, "Name is required").max(255),
  email: z.union([z.literal(""), z.email("Enter a valid email")]),
  phone: text(64),
  department: text(128),
  company_id: z.string(),
  user_id: z.string(),
  active: z.boolean(),
  extra_fields: z.record(z.string(), z.unknown()),
})
type Values = z.infer<typeof schema>

function PersonDialog({
  person,
  onClose,
}: {
  person?: PersonPublic
  onClose: () => void
}) {
  const { can } = useAuth()
  const canLink = can("assets:manage")
  const { companies } = useAssetLookups()
  const definitions = useFieldSet("person")
  // Name and email of app users; only for people managers (assets:manage).
  const users = useQuery({
    ...assetsListUserCandidatesOptions({ query: { limit: 100 } }),
    enabled: canLink,
  })
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      display_name: person?.display_name ?? "",
      email: person?.email ?? "",
      phone: person?.phone ?? "",
      department: person?.department ?? "",
      company_id: person?.company_id ?? "",
      user_id: person?.user_id ?? "",
      active: person?.active ?? true,
      extra_fields: person?.extra_fields ?? {},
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
        // Without assets:manage the link is sent back unchanged.
        user_id: canLink ? values.user_id || null : (person?.user_id ?? null),
        email: values.email || null,
        phone: values.phone || null,
        department: values.department || null,
        company_id: values.company_id || null,
        extra_fields: pickDefined(definitions, values.extra_fields),
      }
      return person
        ? AssetsService.updatePerson({ path: { person_id: person.id }, body })
        : AssetsService.createPerson({ body })
    },
    person ? "Person saved" : "Person created",
    onClose,
  )
  return (
    <EditDialog
      title={person ? `Edit ${person.display_name}` : "New person"}
      description="People assets are assigned to: colleagues, family members or external contacts of a company."
      pending={save.isPending}
      submitLabel={person ? "Save" : "Create person"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <TextField form={form} name="display_name" label="Name" maxLength={255} />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField form={form} name="email" label="Email" type="email" />
        <TextField
          form={form}
          name="phone"
          label="Phone"
          type="tel"
          maxLength={64}
        />
        <TextField
          form={form}
          name="department"
          label="Department"
          maxLength={128}
        />
        <div className="space-y-2">
          <Label htmlFor="person-company">Company</Label>
          <Controller
            control={form.control}
            name="company_id"
            render={({ field }) => (
              <SearchableSelect
                id="person-company"
                value={field.value}
                onValueChange={field.onChange}
                options={[
                  { value: "", label: "None (internal)" },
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
      </div>
      {canLink && (
        <div className="space-y-2">
          <Label htmlFor="person-user">App user</Label>
          <Controller
            control={form.control}
            name="user_id"
            render={({ field }) => (
              <SearchableSelect
                id="person-user"
                value={field.value}
                onValueChange={(value) => {
                  field.onChange(value)
                  const user = users.data?.data.find(
                    (item) => item.id === value,
                  )
                  if (user && !form.getValues("email"))
                    form.setValue("email", user.email, { shouldDirty: true })
                }}
                aria-describedby="person-user-help"
                options={[
                  { value: "", label: "No login (person only)" },
                  ...(users.data?.data ?? []).map((item) => ({
                    value: item.id,
                    label: item.full_name || item.email,
                    description: item.active
                      ? item.email
                      : `${item.email} · inactive`,
                    keywords: [item.email],
                    disabled: !!item.person_id && item.person_id !== person?.id,
                  })),
                ]}
                searchPlaceholder="Search users…"
              />
            )}
          />
          <p id="person-user-help" className="text-sm text-muted-foreground">
            Links this person to a login. Users already linked to someone else
            are disabled.
          </p>
        </div>
      )}
      <CheckboxField
        form={form}
        name="active"
        label="Active"
        description="Inactive people keep their history but are not offered for new assignments."
      />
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

export function PeoplePanel() {
  const { can } = useAuth()
  const confirm = useConfirm()
  const { companies } = useAssetLookups()
  const [search, setSearch] = useState("")
  const [page, setPage] = useState(0)
  const [dialog, setDialog] = useState<{ person?: PersonPublic } | null>(null)
  const [openId, setOpenId] = useState<string | null>(null)
  const people = useQuery(
    assetsListPeopleOptions({
      query: {
        q: search.trim() || undefined,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
    }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deletePerson({ path: { person_id: id } }),
    "Person deleted",
  )
  const companyNames = new Map(
    (companies.data?.data ?? []).map((item) => [item.id, item.name]),
  )
  const canWrite = can("assets:write")
  const openPerson = people.data?.data.find((item) => item.id === openId)
  const columns: DataTableColumn<PersonPublic>[] = [
    {
      header: "Name",
      cell: ({ row }) => (
        <div>
          <button
            type="button"
            className="text-left font-medium underline-offset-4 hover:underline"
            onClick={() => setOpenId(row.original.id)}
          >
            {row.original.display_name}
          </button>
          {!row.original.active && (
            <Badge variant="secondary" className="ml-2">
              inactive
            </Badge>
          )}
          {row.original.user_id && (
            <Badge variant="outline" className="ml-2">
              app user
            </Badge>
          )}
        </div>
      ),
    },
    { header: "Department", accessorKey: "department" },
    {
      header: "Company",
      cell: ({ row }) =>
        row.original.company_id
          ? (companyNames.get(row.original.company_id) ?? "—")
          : "—",
    },
    {
      header: "Contact",
      cell: ({ row }) => (
        <div className="text-sm">
          {row.original.email && <div>{row.original.email}</div>}
          {row.original.phone && <div>{row.original.phone}</div>}
        </div>
      ),
    },
    {
      id: "actions",
      header: () => <span className="sr-only">Actions</span>,
      cell: ({ row }) => (
        <RowActionsMenu
          label={`Actions for ${row.original.display_name}`}
          actions={[
            {
              label: "Open",
              icon: <Eye />,
              onSelect: () => setOpenId(row.original.id),
            },
            {
              label: "Edit",
              icon: <Pencil />,
              onSelect: () => setDialog({ person: row.original }),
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
                    title: `Delete ${row.original.display_name}?`,
                    description:
                      "Only people without assigned assets can be deleted. Set them inactive otherwise.",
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
          <Label htmlFor="person-search">Search</Label>
          <Input
            id="person-search"
            type="search"
            value={search}
            placeholder="Name, email or department"
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(0)
            }}
          />
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          <ExportMenu
            name="people"
            fetch={async (format) =>
              (
                await AssetsService.exportMasterData({
                  path: { entity: "people" },
                  query: { format },
                  responseType: "blob",
                })
              ).data
            }
          />
          {canWrite && <MasterImportButton entity="people" />}
          {canWrite && (
            <Button onClick={() => setDialog({})}>
              <Plus /> New person
            </Button>
          )}
        </div>
      </div>
      <QueryState
        pending={people.isPending}
        error={people.isError}
        loadingMessage="Loading people…"
        errorMessage="Could not load people."
        onRetry={() => void people.refetch()}
        skeleton="table"
      />
      {people.data &&
        (people.data.count === 0 && !search ? (
          <EmptyState
            icon={Users}
            title="No people yet"
            description="Add the people assets are assigned to."
          />
        ) : (
          <>
            <DataTable
              columns={columns}
              data={people.data.data}
              manualPagination
              emptyMessage="Nobody matches the search."
            />
            <Pager
              page={page}
              onPageChange={setPage}
              count={people.data.count}
              pageSize={PAGE_SIZE}
              noun="people"
              hideWhenSinglePage
              busy={people.isFetching}
            />
          </>
        ))}
      {dialog && (
        <PersonDialog person={dialog.person} onClose={() => setDialog(null)} />
      )}
      {openPerson && !dialog && (
        <PersonDetail
          person={openPerson}
          companyName={
            openPerson.company_id
              ? companyNames.get(openPerson.company_id)
              : undefined
          }
          onClose={() => setOpenId(null)}
          onEdit={() => setDialog({ person: openPerson })}
        />
      )}
    </div>
  )
}
