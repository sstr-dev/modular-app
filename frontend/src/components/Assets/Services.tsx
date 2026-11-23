import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery } from "@tanstack/react-query"
import {
  ExternalLink,
  Eye,
  List,
  Network,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react"
import { useEffect, useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import { AssetsService, type ServicePublic } from "@/client"
import {
  assetsGetServiceOptions,
  assetsListProductsOptions,
  assetsListServicesOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { DetailPanel } from "@/components/Common/DetailPanel"
import { EmptyState } from "@/components/Common/EmptyState"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import { CoveringContracts } from "./Contracts"
import { type ExtraFields, useAssetMutation, useFieldSet } from "./common"
import { DocumentList } from "./Documents"
import { EditDialog } from "./EditDialog"
import {
  ExtraFieldsInputs,
  formatExtraValue,
  pickDefined,
  usePrefilledDefaults,
} from "./ExtraFields"
import { fieldKey } from "./FieldDefinitionsEditor"
import { LinkedObjects } from "./Links"
import { SelectField, usePickerOptions } from "./Pickers"
import { CmdbGraph, ciIcon, ImpactList, RelationList } from "./Relations"
import { ServiceTransferButtons } from "./StructuredImport"

type Kind = ServicePublic["kind"]
type Status = ServicePublic["status"]
type Environment = ServicePublic["environment"]
type Criticality = ServicePublic["criticality"]
type Deployment = NonNullable<ServicePublic["deployment"]>

export const serviceKinds: Record<Kind, string> = {
  business: "Business service",
  application: "Application",
  technical: "Technical service",
}
export const serviceStatuses: Record<Status, string> = {
  planned: "Planned",
  active: "Active",
  deprecated: "Deprecated",
  retired: "Retired",
}
export const serviceStatusVariant = (status: Status) =>
  (
    ({
      planned: "info",
      active: "success",
      deprecated: "warning",
      retired: "secondary",
    }) as const
  )[status]
const environments: Record<Environment, string> = {
  prod: "Production",
  staging: "Staging",
  test: "Test",
  dev: "Development",
}
const criticalities: Record<Criticality, string> = {
  low: "Low",
  medium: "Medium",
  high: "High",
  critical: "Critical",
}
const criticalityVariant = (value: Criticality) =>
  (
    ({
      low: "secondary",
      medium: "secondary",
      high: "warning",
      critical: "danger",
    }) as const
  )[value]
const deployments: Record<Deployment, string> = {
  container: "Container",
  kubernetes: "Kubernetes",
  vm: "Virtual machine",
  bare_metal: "Bare metal",
  saas: "SaaS",
}

const url = z
  .string()
  .trim()
  .max(512)
  .regex(/^(https?:\/\/\S+)?$/, "http(s) address or empty")

const serviceSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(255),
  key: z
    .string()
    .trim()
    .regex(/^[a-z0-9][a-z0-9_.-]{0,63}$/, "Lower case letters, digits, _ . -"),
  kind: z.enum(["business", "application", "technical"]),
  environment: z.enum(["prod", "staging", "test", "dev"]),
  status: z.enum(["planned", "active", "deprecated", "retired"]),
  criticality: z.enum(["low", "medium", "high", "critical"]),
  owner_person_id: z.string(),
  software_product_id: z.string(),
  version: z.string().trim().max(64),
  deployment: z.string(),
  container_image: z.string().trim().max(255),
  container_name: z.string().trim().max(128),
  url,
  documentation_url: url,
  catalog_visible: z.boolean(),
  catalog_category: z.string().trim().max(64),
  description: z.string().max(10000),
  extra_fields: z.record(z.string(), z.unknown()),
})
type ServiceValues = z.infer<typeof serviceSchema>

function ServiceDialog({
  service,
  onClose,
}: {
  service?: ServicePublic
  onClose: () => void
}) {
  const options = usePickerOptions()
  const definitions = useFieldSet("service")
  const products = useQuery(
    assetsListProductsOptions({ query: { limit: 200 } }),
  )
  const form = useForm<ServiceValues>({
    resolver: zodResolver(serviceSchema),
    defaultValues: {
      name: service?.name ?? "",
      key: service?.key ?? "",
      kind: service?.kind ?? "application",
      environment: service?.environment ?? "prod",
      status: service?.status ?? "active",
      criticality: service?.criticality ?? "medium",
      owner_person_id: service?.owner_person_id ?? "",
      software_product_id: service?.software_product_id ?? "",
      version: service?.version ?? "",
      deployment: service?.deployment ?? "",
      container_image: service?.container_image ?? "",
      container_name: service?.container_name ?? "",
      url: service?.url ?? "",
      documentation_url: service?.documentation_url ?? "",
      catalog_visible: service?.catalog_visible ?? false,
      catalog_category: service?.catalog_category ?? "",
      description: service?.description ?? "",
      extra_fields: service?.extra_fields ?? {},
    },
  })
  usePrefilledDefaults(
    definitions,
    undefined,
    () => form.getValues("extra_fields") as ExtraFields,
    (values) => form.setValue("extra_fields", values),
  )
  const name = form.watch("name")
  useEffect(() => {
    if (!service && !form.getFieldState("key").isDirty)
      form.setValue("key", name.trim() ? fieldKey(name) : "")
  }, [name, service, form])
  const deployment = form.watch("deployment")
  const catalog = form.watch("catalog_visible")
  const save = useAssetMutation(
    async (values: ServiceValues) => {
      const body = {
        ...values,
        owner_person_id: values.owner_person_id || null,
        software_product_id: values.software_product_id || null,
        version: values.version || null,
        deployment: (values.deployment || null) as Deployment | null,
        container_image: values.container_image || null,
        container_name: values.container_name || null,
        url: values.url || null,
        documentation_url: values.documentation_url || null,
        catalog_category: values.catalog_category || null,
        description: values.description.trim() || null,
        extra_fields: pickDefined(definitions, values.extra_fields),
      }
      return service
        ? AssetsService.updateService({
            path: { service_id: service.id },
            body,
          })
        : AssetsService.createService({ body })
    },
    service ? "Service saved" : "Service created",
    onClose,
  )
  const select = (
    id: string,
    label: string,
    field: "kind" | "environment" | "status" | "criticality" | "deployment",
    choices: Record<string, string>,
    empty?: string,
  ) => (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect id={id} {...form.register(field)}>
        {empty !== undefined && <option value="">{empty}</option>}
        {Object.entries(choices).map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </NativeSelect>
    </div>
  )
  return (
    <EditDialog
      wide
      title={service ? `Edit ${service.name}` : "New service"}
      description="Business services, applications and technical services such as databases or containers. Relate them to assets afterwards."
      pending={save.isPending}
      submitLabel={service ? "Save" : "Create service"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField form={form} name="name" label="Name" maxLength={255} />
        <TextField
          form={form}
          name="key"
          label="Key"
          maxLength={64}
          description="Unique per environment, e.g. paperless."
        />
        {select("service-kind", "Kind", "kind", serviceKinds)}
        {select(
          "service-environment",
          "Environment",
          "environment",
          environments,
        )}
        {select("service-status", "Status", "status", serviceStatuses)}
        {select(
          "service-criticality",
          "Criticality",
          "criticality",
          criticalities,
        )}
        <Controller
          control={form.control}
          name="owner_person_id"
          render={({ field }) => (
            <SelectField
              id="service-owner"
              label="Responsible"
              value={field.value}
              onChange={field.onChange}
              options={options.people("Nobody")}
            />
          )}
        />
        <Controller
          control={form.control}
          name="software_product_id"
          render={({ field }) => (
            <SelectField
              id="service-product"
              label="Software product"
              value={field.value}
              onChange={field.onChange}
              options={[
                { value: "", label: "None" },
                ...(products.data?.data ?? []).map((product) => ({
                  value: product.id,
                  label: product.name,
                  description: product.manufacturer_name ?? undefined,
                })),
              ]}
            />
          )}
        />
        <TextField form={form} name="version" label="Version" maxLength={64} />
        {select(
          "service-deployment",
          "Deployment",
          "deployment",
          deployments,
          "Not set",
        )}
        {deployment === "container" && (
          <>
            <TextField
              form={form}
              name="container_image"
              label="Image"
              maxLength={255}
              placeholder="redis:7"
            />
            <TextField
              form={form}
              name="container_name"
              label="Container name"
              maxLength={128}
              description="Name on the host."
            />
          </>
        )}
        <TextField
          form={form}
          name="url"
          label="Address"
          maxLength={512}
          placeholder="https://"
        />
        <TextField
          form={form}
          name="documentation_url"
          label="Documentation"
          maxLength={512}
          placeholder="https://"
        />
        <CheckboxField
          form={form}
          name="catalog_visible"
          label="Show in the service catalog"
          description="Every signed-in user sees name, description, status, links and the responsible person."
        />
        {catalog && (
          <TextField
            form={form}
            name="catalog_category"
            label="Catalog category"
            maxLength={64}
            placeholder="Communication"
          />
        )}
      </div>
      <TextField
        form={form}
        name="description"
        label="Description"
        multiline
        rows={3}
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

function ServiceDetail({
  serviceId,
  onClose,
  onEdit,
}: {
  serviceId: string
  onClose: () => void
  onEdit: (service: ServicePublic) => void
}) {
  const { can } = useAuth()
  const definitions = useFieldSet("service")
  const query = useQuery(
    assetsGetServiceOptions({ path: { service_id: serviceId } }),
  )
  const service = query.data
  const item = service
    ? { id: service.id, type: "service" as const, name: service.name }
    : null
  return (
    <DetailPanel
      open
      onOpenChange={(value) => !value && onClose()}
      title={service?.name ?? "Service"}
      description={
        service
          ? [
              serviceKinds[service.kind],
              environments[service.environment],
              service.key,
            ].join(" · ")
          : ""
      }
    >
      <QueryState
        pending={query.isPending}
        error={query.isError}
        loadingMessage="Loading service…"
        errorMessage="Could not load the service."
        onRetry={() => void query.refetch()}
      />
      {service && item && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={serviceStatusVariant(service.status)}>
              {serviceStatuses[service.status]}
            </Badge>
            <Badge variant={criticalityVariant(service.criticality)}>
              {criticalities[service.criticality]} criticality
            </Badge>
            {service.catalog_visible && (
              <Badge variant="outline">
                In catalog
                {service.catalog_category
                  ? `: ${service.catalog_category}`
                  : ""}
              </Badge>
            )}
            {can("assets:write") && (
              <Button
                size="sm"
                variant="outline"
                className="ml-auto"
                onClick={() => onEdit(service)}
              >
                <Pencil /> Edit
              </Button>
            )}
          </div>
          <dl className="grid grid-cols-2 gap-3 text-sm">
            {(
              [
                ["Responsible", service.owner_name],
                ["Product", service.product_name],
                ["Version", service.version],
                [
                  "Deployment",
                  service.deployment ? deployments[service.deployment] : null,
                ],
                ["Image", service.container_image],
                ["Container name", service.container_name],
                ...definitions.map(
                  (definition) =>
                    [
                      definition.label,
                      formatExtraValue(
                        definition,
                        service.extra_fields[definition.key],
                      ),
                    ] as const,
                ),
              ] as const
            )
              .filter(([, value]) => value && value !== "—")
              .map(([label, value]) => (
                <div key={label}>
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="break-words">{value}</dd>
                </div>
              ))}
          </dl>
          {(service.url || service.documentation_url) && (
            <div className="flex flex-wrap gap-3 text-sm">
              {service.url && (
                <a
                  href={service.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 underline-offset-4 hover:underline"
                >
                  <ExternalLink className="size-4" /> Open
                </a>
              )}
              {service.documentation_url && (
                <a
                  href={service.documentation_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 underline-offset-4 hover:underline"
                >
                  <ExternalLink className="size-4" /> Documentation
                </a>
              )}
            </div>
          )}
          {service.description && (
            <p className="whitespace-pre-wrap text-sm">{service.description}</p>
          )}
          <h3 className="font-medium">Linked agent</h3>
          <LinkedObjects serviceId={service.id} />
          <h3 className="font-medium">Relations</h3>
          <RelationList item={item} />
          <h3 className="font-medium">Impact</h3>
          <ImpactList item={item} />
          <h3 className="font-medium">Contracts</h3>
          <CoveringContracts serviceId={service.id} />
          <h3 className="font-medium">Documents</h3>
          <DocumentList
            target="service"
            targetId={service.id}
            canWrite={can("assets:write")}
          />
        </>
      )}
    </DetailPanel>
  )
}

const PAGE_SIZE = 50

export function ServicesPanel({
  openId,
  onOpenChange,
}: {
  /** Service shown in the detail panel (from the URL). */
  openId?: string
  onOpenChange: (id: string | undefined) => void
}) {
  const { can } = useAuth()
  const confirm = useConfirm()
  const [view, setView] = useState<"list" | "graph">("list")
  const [search, setSearch] = useState("")
  const [kind, setKind] = useState<Kind | "">("")
  const [status, setStatus] = useState<Status | "">("")
  const [environment, setEnvironment] = useState<Environment | "">("")
  const [page, setPage] = useState(0)
  const [editing, setEditing] = useState<{ service?: ServicePublic } | null>(
    null,
  )
  const services = useQuery(
    assetsListServicesOptions({
      query: {
        q: search.trim() || undefined,
        kind: kind || undefined,
        status: status || undefined,
        environment: environment || undefined,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
    }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteService({ path: { service_id: id } }),
    "Service deleted",
  )
  const canWrite = can("assets:write")
  const filtered = Boolean(search || kind || status || environment)
  const columns: DataTableColumn<ServicePublic>[] = [
    {
      header: "Service",
      cell: ({ row }) => {
        const Icon = ciIcon({ type: "service", detail: row.original.kind })
        return (
          <button
            type="button"
            className="flex items-center gap-2 text-left"
            onClick={() => onOpenChange(row.original.id)}
          >
            <Icon
              className="size-4 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
            <span>
              <span className="font-medium underline-offset-4 hover:underline">
                {row.original.name}
              </span>
              <span className="block text-xs text-muted-foreground">
                {[
                  serviceKinds[row.original.kind],
                  row.original.environment === "prod"
                    ? null
                    : environments[row.original.environment],
                  row.original.container_image,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            </span>
          </button>
        )
      },
    },
    {
      header: "Status",
      cell: ({ row }) => (
        <Badge variant={serviceStatusVariant(row.original.status)}>
          {serviceStatuses[row.original.status]}
        </Badge>
      ),
    },
    {
      header: "Criticality",
      cell: ({ row }) => (
        <Badge variant={criticalityVariant(row.original.criticality)}>
          {criticalities[row.original.criticality]}
        </Badge>
      ),
    },
    {
      header: "Responsible",
      cell: ({ row }) => row.original.owner_name ?? "—",
    },
    {
      header: "Relations",
      cell: ({ row }) => (
        <span className="tabular-nums">{row.original.relation_count}</span>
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
              onSelect: () => onOpenChange(row.original.id),
            },
            {
              label: "Edit",
              icon: <Pencil />,
              onSelect: () => setEditing({ service: row.original }),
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
                      "Its relations and documents attached only to it are deleted too; contract lines stay.",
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
  const filter = <T extends string>(
    id: string,
    label: string,
    value: T | "",
    onChange: (value: T | "") => void,
    choices: Record<T, string>,
    all: string,
  ) => (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect
        id={id}
        value={value}
        onChange={(event) => {
          onChange(event.target.value as T | "")
          setPage(0)
        }}
      >
        <option value="">{all}</option>
        {Object.entries(choices).map(([key, text]) => (
          <option key={key} value={key}>
            {text as string}
          </option>
        ))}
      </NativeSelect>
    </div>
  )
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <fieldset className="inline-flex rounded-md border p-0.5">
          <legend className="sr-only">View</legend>
          {(["list", "graph"] as const).map((mode) => (
            <Button
              key={mode}
              size="sm"
              variant={view === mode ? "secondary" : "ghost"}
              aria-pressed={view === mode}
              onClick={() => setView(mode)}
            >
              {mode === "list" ? <List /> : <Network />}
              {mode === "list" ? "List" : "Graph"}
            </Button>
          ))}
        </fieldset>
        {view === "list" && (
          <>
            <div className="space-y-1">
              <Label htmlFor="service-search">Search</Label>
              <Input
                id="service-search"
                type="search"
                value={search}
                placeholder="Name, key or container"
                onChange={(event) => {
                  setSearch(event.target.value)
                  setPage(0)
                }}
              />
            </div>
            {filter(
              "service-filter-kind",
              "Kind",
              kind,
              setKind,
              serviceKinds,
              "All kinds",
            )}
            {filter(
              "service-filter-status",
              "Status",
              status,
              setStatus,
              serviceStatuses,
              "All statuses",
            )}
            {filter(
              "service-filter-environment",
              "Environment",
              environment,
              setEnvironment,
              environments,
              "All environments",
            )}
          </>
        )}
        <div className="ml-auto flex flex-wrap gap-2">
          <ServiceTransferButtons />
          {canWrite && (
            <Button onClick={() => setEditing({})}>
              <Plus /> New service
            </Button>
          )}
        </div>
      </div>
      {view === "graph" ? (
        <CmdbGraph onOpenService={(id) => onOpenChange(id)} />
      ) : (
        <>
          <QueryState
            pending={services.isPending}
            error={services.isError}
            loadingMessage="Loading services…"
            errorMessage="Could not load services."
            onRetry={() => void services.refetch()}
            skeleton="table"
          />
          {services.data &&
            (services.data.count === 0 && !filtered ? (
              <EmptyState
                icon={Network}
                title="No services yet"
                description="Applications, business and technical services (also containers), related to the assets they run on and to each other."
              />
            ) : (
              <>
                <DataTable
                  columns={columns}
                  data={services.data.data}
                  manualPagination
                  emptyMessage="No service matches the filter."
                />
                <Pager
                  page={page}
                  onPageChange={setPage}
                  count={services.data.count}
                  pageSize={PAGE_SIZE}
                  noun="services"
                  hideWhenSinglePage
                  busy={services.isFetching}
                />
              </>
            ))}
        </>
      )}
      {editing && (
        <ServiceDialog
          service={editing.service}
          onClose={() => setEditing(null)}
        />
      )}
      {openId && !editing && (
        <ServiceDetail
          serviceId={openId}
          onClose={() => onOpenChange(undefined)}
          onEdit={(service) => setEditing({ service })}
        />
      )}
    </div>
  )
}
