import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import {
  Boxes,
  List,
  MapPin,
  Network,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react"
import { useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import { AssetsService, type LocationPublic } from "@/client"
import { assetsAssetTreeOptions } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { TextField } from "@/components/Common/FormFields"
import {
  Graph,
  type GraphEdge,
  type GraphNode,
} from "@/components/Common/Graph"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import { AssetStatusBadge } from "./AssetLifecycle"
import {
  type ExtraFields,
  locationKinds,
  locationOptions,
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
import { MasterImportButton } from "./StructuredImport"

const schema = z.object({
  name: z.string().trim().min(1, "Name is required").max(128),
  kind: z.enum([
    "site",
    "building",
    "room",
    "rack",
    "shelf",
    "datacenter",
    "other",
  ]),
  parent_id: z.string(),
  company_id: z.string(),
  description: z.string().max(10000),
  extra_fields: z.record(z.string(), z.unknown()),
})
type Values = z.infer<typeof schema>

/** Ids of a location and everything below it (not allowed as new parent). */
function subtree(locations: LocationPublic[], id: string) {
  const ids = new Set([id])
  let grew = true
  while (grew) {
    grew = false
    for (const item of locations)
      if (item.parent_id && ids.has(item.parent_id) && !ids.has(item.id)) {
        ids.add(item.id)
        grew = true
      }
  }
  return ids
}

function LocationDialog({
  location,
  parentId,
  onClose,
}: {
  location?: LocationPublic
  parentId?: string
  onClose: () => void
}) {
  const { locations, companies } = useAssetLookups()
  const definitions = useFieldSet("location")
  const all = locations.data?.data ?? []
  const excluded = location ? subtree(all, location.id) : new Set<string>()
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: location?.name ?? "",
      kind: (location?.kind as Values["kind"]) ?? "other",
      parent_id: location?.parent_id ?? parentId ?? "",
      company_id: location?.company_id ?? "",
      description: location?.description ?? "",
      extra_fields: location?.extra_fields ?? {},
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
        parent_id: values.parent_id || null,
        company_id: values.company_id || null,
        description: values.description.trim() || null,
        extra_fields: pickDefined(definitions, values.extra_fields),
      }
      return location
        ? AssetsService.updateLocation({
            path: { location_id: location.id },
            body,
          })
        : AssetsService.createLocation({ body })
    },
    location ? "Location saved" : "Location created",
    onClose,
  )
  return (
    <EditDialog
      title={location ? `Edit ${location.name}` : "New location"}
      description="Locations form a tree, e.g. building → room → rack. Names are unique below the same parent."
      pending={save.isPending}
      submitLabel={location ? "Save" : "Create location"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <TextField form={form} name="name" label="Name" maxLength={128} />
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="location-kind">Kind</Label>
          <NativeSelect id="location-kind" {...form.register("kind")}>
            {Object.entries(locationKinds).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-2">
          <Label htmlFor="location-parent">Inside</Label>
          <Controller
            control={form.control}
            name="parent_id"
            render={({ field }) => (
              <SearchableSelect
                id="location-parent"
                value={field.value}
                onValueChange={field.onChange}
                options={locationOptions(
                  all.filter((item) => !excluded.has(item.id)),
                  "Top level",
                )}
                searchPlaceholder="Search locations…"
              />
            )}
          />
        </div>
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor="location-company">Operated by</Label>
          <Controller
            control={form.control}
            name="company_id"
            render={({ field }) => (
              <SearchableSelect
                id="location-company"
                value={field.value}
                onValueChange={field.onChange}
                options={[
                  { value: "", label: "Own location" },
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
      <TextField
        form={form}
        name="description"
        label="Description"
        multiline
        rows={2}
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

/**
 * Locations and the assets placed in them as a tree: location → sub-location
 * → asset → asset installed in it. Click a location to list its assets, an
 * asset to open it.
 */
function LocationGraph({ locations }: { locations: LocationPublic[] }) {
  const navigate = useNavigate()
  const [withAssets, setWithAssets] = useState(true)
  const tree = useQuery({ ...assetsAssetTreeOptions(), enabled: withAssets })
  const known = new Set(locations.map((item) => item.id))
  const graphNodes: GraphNode[] = locations.map((item) => ({
    id: item.id,
    label: item.name,
    sublabel:
      locationKinds[item.kind as keyof typeof locationKinds] ?? item.kind,
    icon: MapPin,
  }))
  const graphEdges: GraphEdge[] = locations
    .filter((item) => item.parent_id && known.has(item.parent_id))
    .map((item) => ({ source: item.parent_id as string, target: item.id }))
  const assets = withAssets
    ? (tree.data?.data ?? []).filter(
        (item) => item.parent_id || item.location_id,
      )
    : []
  const assetIds = new Set(assets.map((item) => item.id))
  for (const asset of assets) {
    graphNodes.push({
      id: asset.id,
      label: asset.name,
      sublabel: asset.type_name,
      icon: Boxes,
      variant: "muted",
      badge: <AssetStatusBadge status={asset.status} />,
    })
    const container =
      asset.parent_id && assetIds.has(asset.parent_id)
        ? asset.parent_id
        : asset.location_id && known.has(asset.location_id)
          ? asset.location_id
          : null
    if (container) graphEdges.push({ source: container, target: asset.id })
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <div className="flex items-center gap-2">
          <Checkbox
            id="graph-assets"
            checked={withAssets}
            onCheckedChange={(checked) => setWithAssets(checked === true)}
          />
          <Label htmlFor="graph-assets" className="font-normal">
            Show assets
          </Label>
        </div>
        {tree.data?.truncated && (
          <span className="text-muted-foreground">
            Showing the first 5000 assets.
          </span>
        )}
        <span className="text-muted-foreground">
          Assets without location are not shown.
        </span>
      </div>
      <Graph
        label="Locations and assets"
        nodes={graphNodes}
        edges={graphEdges}
        onNodeClick={(id) =>
          known.has(id)
            ? void navigate({ to: "/assets", search: { location: id } })
            : void navigate({ to: "/assets/$assetId", params: { assetId: id } })
        }
      />
    </div>
  )
}

type Node = LocationPublic & { depth: number }

/** Depth-first order with depth for indentation. */
function flatten(locations: LocationPublic[]): Node[] {
  const children = new Map<string | null, LocationPublic[]>()
  const known = new Set(locations.map((item) => item.id))
  for (const item of locations) {
    const parent =
      item.parent_id && known.has(item.parent_id) ? item.parent_id : null
    children.set(parent, [...(children.get(parent) ?? []), item])
  }
  const result: Node[] = []
  const visit = (parent: string | null, depth: number) => {
    for (const item of children.get(parent) ?? []) {
      result.push({ ...item, depth })
      if (depth < 64) visit(item.id, depth + 1)
    }
  }
  visit(null, 0)
  return result
}

export function LocationsPanel() {
  const { can } = useAuth()
  const confirm = useConfirm()
  const { locations } = useAssetLookups()
  const [dialog, setDialog] = useState<{
    location?: LocationPublic
    parentId?: string
  } | null>(null)
  const [view, setView] = useState<"list" | "graph">("list")
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteLocation({ path: { location_id: id } }),
    "Location deleted",
  )
  const nodes = flatten(locations.data?.data ?? [])
  const canWrite = can("assets:write")
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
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
        <div className="ml-auto flex flex-wrap gap-2">
          <ExportMenu
            name="locations"
            fetch={async (format) =>
              (
                await AssetsService.exportMasterData({
                  path: { entity: "locations" },
                  query: { format },
                  responseType: "blob",
                })
              ).data
            }
          />
          {canWrite && <MasterImportButton entity="locations" />}
          {canWrite && (
            <Button onClick={() => setDialog({})}>
              <Plus /> New location
            </Button>
          )}
        </div>
      </div>
      {view === "graph" && locations.data && (
        <LocationGraph locations={locations.data.data} />
      )}
      <QueryState
        pending={locations.isPending}
        error={locations.isError}
        loadingMessage="Loading locations…"
        errorMessage="Could not load locations."
        onRetry={() => void locations.refetch()}
        skeleton="table"
      />
      {locations.data && nodes.length === 0 && (
        <EmptyState
          icon={MapPin}
          title="No locations yet"
          description="Add sites, buildings, rooms or racks to place assets."
        />
      )}
      {view === "list" && nodes.length > 0 && (
        <ul className="divide-y rounded-md border">
          {nodes.map((node) => (
            <li
              key={node.id}
              className="flex items-center gap-3 py-2 pr-2"
              style={{ paddingLeft: `${0.75 + node.depth * 1.25}rem` }}
            >
              <MapPin className="size-4 shrink-0 text-muted-foreground" />
              <div className="min-w-0 flex-1">
                <span className="font-medium">{node.name}</span>{" "}
                <span className="text-xs text-muted-foreground">
                  {locationKinds[node.kind as keyof typeof locationKinds] ??
                    node.kind}
                </span>
              </div>
              {node.asset_count > 0 && (
                <Badge variant="secondary" asChild>
                  <Link to="/assets" search={{ location: node.id }}>
                    {node.asset_count}{" "}
                    {node.asset_count === 1 ? "asset" : "assets"}
                  </Link>
                </Badge>
              )}
              <RowActionsMenu
                label={`Actions for ${node.name}`}
                actions={[
                  {
                    label: "Add location inside",
                    icon: <Plus />,
                    onSelect: () => setDialog({ parentId: node.id }),
                    hidden: !canWrite,
                  },
                  {
                    label: "Edit",
                    icon: <Pencil />,
                    onSelect: () => setDialog({ location: node }),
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
                          title: `Delete ${node.name}?`,
                          description:
                            "Only empty locations can be deleted (no locations or assets inside).",
                          confirmLabel: "Delete",
                          destructive: true,
                        })
                      )
                        remove.mutate(node.id)
                    },
                  },
                ]}
              />
            </li>
          ))}
        </ul>
      )}
      {dialog && (
        <LocationDialog
          location={dialog.location}
          parentId={dialog.parentId}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}
