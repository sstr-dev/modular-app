import { zodResolver } from "@hookform/resolvers/zod"
import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import {
  AppWindow,
  Boxes,
  BriefcaseBusiness,
  Cog,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react"
import { useEffect, useState } from "react"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import {
  type AssetStatus,
  AssetsService,
  type CiNode,
  type CiRef,
  type RelationPublic,
} from "@/client"
import {
  assetsCmdbGraphOptions,
  assetsListRelationsOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { CheckboxField, TextField } from "@/components/Common/FormFields"
import {
  Graph,
  type GraphEdge,
  type GraphLegendItem,
  type GraphNode,
  type GraphStatus,
  type GraphTone,
} from "@/components/Common/Graph"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import { statusLabels, useAssetMutation } from "./common"
import { EditDialog } from "./EditDialog"
import { SelectField, usePickerOptions } from "./Pickers"

export type RelationKind = RelationPublic["kind"]

/** Mirrors `KINDS` in backend/app/modules/assets/cmdb.py. */
export const relationKinds: Record<
  RelationKind,
  { label: string; inverse: string; required: boolean }
> = {
  runs_on: { label: "runs on", inverse: "hosts", required: true },
  depends_on: { label: "depends on", inverse: "is needed by", required: true },
  connected_to: {
    label: "is connected to",
    inverse: "has connected",
    required: true,
  },
  routes_through: {
    label: "routes through",
    inverse: "routes traffic of",
    required: true,
  },
  powered_by: { label: "is powered by", inverse: "powers", required: true },
  backed_up_by: {
    label: "is backed up by",
    inverse: "backs up",
    required: false,
  },
  part_of: { label: "is part of", inverse: "consists of", required: true },
  member_of: { label: "is member of", inverse: "has member", required: false },
}

const kindKeys = Object.keys(relationKinds) as RelationKind[]

/** A configuration item as the relation dialogs see it. */
export type Ci = { id: string; type: "asset" | "service"; name: string }

export const ciIcon = (node: Pick<CiRef, "type" | "detail">) => {
  if (node.type === "asset") return Boxes
  if (node.detail?.startsWith("business")) return BriefcaseBusiness
  if (node.detail?.startsWith("technical")) return Cog
  return AppWindow
}

/** Link target of an item: asset page, or the service in the services tab. */
export function CiLink({
  item,
}: {
  item: Pick<CiRef, "id" | "type" | "name">
}) {
  return item.type === "asset" ? (
    <Link
      to="/assets/$assetId"
      params={{ assetId: item.id }}
      className="font-medium underline-offset-4 hover:underline"
    >
      {item.name}
    </Link>
  ) : (
    <Link
      to="/assets"
      search={{ tab: "services", service: item.id }}
      className="font-medium underline-offset-4 hover:underline"
    >
      {item.name}
    </Link>
  )
}

const relationSchema = z.object({
  // "<kind>:forward" (this item is the source) or "<kind>:inverse"
  phrase: z.string().min(1),
  other: z.string().min(1, "Choose the other item"),
  required: z.boolean(),
  note: z.string().trim().max(255),
})
type RelationValues = z.infer<typeof relationSchema>

/**
 * Create a relation from `item` to another item (phrased from `item`'s point
 * of view, either direction), or edit an existing one (`relation`, ends fixed).
 */
export function RelationDialog({
  item,
  other,
  relation,
  onClose,
}: {
  item: Ci
  /** Preselected other end, e.g. from dragging in the graph. */
  other?: Ci
  relation?: RelationPublic
  onClose: () => void
}) {
  const options = usePickerOptions({ withServices: true })
  const forward = relation ? relation.source.id === item.id : true
  const form = useForm<RelationValues>({
    resolver: zodResolver(relationSchema),
    defaultValues: {
      phrase: relation
        ? `${relation.kind}:${forward ? "forward" : "inverse"}`
        : "depends_on:forward",
      other: relation
        ? (() => {
            const end = forward ? relation.target : relation.source
            return `${end.type}:${end.id}`
          })()
        : other
          ? `${other.type}:${other.id}`
          : "",
      required: relation?.required ?? true,
      note: relation?.note ?? "",
    },
  })
  const phrase = form.watch("phrase")
  useEffect(() => {
    if (!relation && !form.getFieldState("required").isDirty) {
      const kind = phrase.split(":")[0] as RelationKind
      form.setValue("required", relationKinds[kind]?.required ?? true)
    }
  }, [phrase, relation, form])
  const save = useAssetMutation(
    async (values: RelationValues) => {
      const [kind, direction] = values.phrase.split(":") as [
        RelationKind,
        string,
      ]
      if (relation)
        return AssetsService.updateRelation({
          path: { relation_id: relation.id },
          body: { kind, required: values.required, note: values.note || null },
        })
      const [otherType, otherId] = values.other.split(":")
      const ends =
        direction === "forward"
          ? { source: item, target: { type: otherType, id: otherId } }
          : { source: { type: otherType, id: otherId }, target: item }
      return AssetsService.createRelation({
        body: {
          kind,
          required: values.required,
          note: values.note || null,
          [`source_${ends.source.type}_id`]: ends.source.id,
          [`target_${ends.target.type}_id`]: ends.target.id,
        },
      })
    },
    relation ? "Relation saved" : "Relation added",
    onClose,
  )
  // Editing keeps the ends, so only phrases in the stored direction fit.
  const phrases = kindKeys.flatMap((kind) =>
    [
      !relation || forward
        ? { value: `${kind}:forward`, label: relationKinds[kind].label }
        : null,
      !relation || !forward
        ? { value: `${kind}:inverse`, label: relationKinds[kind].inverse }
        : null,
    ].filter((entry) => entry !== null),
  )
  const otherOptions = [
    ...options
      .assets("")
      .slice(1)
      .map((option) => ({
        ...option,
        value: `asset:${option.value}`,
        description: `Asset${option.description ? ` · ${option.description}` : ""}`,
      })),
    ...options
      .services("")
      .slice(1)
      .map((option) => ({
        ...option,
        value: `service:${option.value}`,
        description: `Service · ${option.description}`,
      })),
  ].filter((option) => option.value !== `${item.type}:${item.id}`)
  if (
    other &&
    !otherOptions.some((o) => o.value === `${other.type}:${other.id}`)
  )
    otherOptions.unshift({
      value: `${other.type}:${other.id}`,
      label: other.name,
      description: other.type === "asset" ? "Asset" : "Service",
    })
  return (
    <EditDialog
      title={relation ? "Edit relation" : `Relate ${item.name}`}
      description="Relations say what runs on or depends on what; impact analysis follows them."
      pending={save.isPending}
      submitLabel={relation ? "Save" : "Add relation"}
      onSubmit={form.handleSubmit((values) => save.mutate(values))}
      onClose={onClose}
    >
      <p className="text-sm font-medium">{item.name}</p>
      <div className="space-y-2">
        <Label htmlFor="relation-phrase">Relation</Label>
        <NativeSelect id="relation-phrase" {...form.register("phrase")}>
          {phrases.map((entry) => (
            <option key={entry.value} value={entry.value}>
              {entry.label}
            </option>
          ))}
        </NativeSelect>
      </div>
      <Controller
        control={form.control}
        name="other"
        render={({ field, fieldState }) => (
          <div className="space-y-1">
            <SelectField
              id="relation-other"
              label="Other item"
              value={field.value}
              onChange={field.onChange}
              options={otherOptions}
              disabled={Boolean(relation)}
            />
            {fieldState.error && (
              <p className="text-sm text-destructive">
                {fieldState.error.message}
              </p>
            )}
          </div>
        )}
      />
      <CheckboxField
        form={form}
        name="required"
        label="Required"
        description="Without it the dependent item fails; otherwise it only runs degraded (e.g. backups)."
      />
      <TextField
        form={form}
        name="note"
        label="Note"
        maxLength={255}
        placeholder="Port, database name, …"
      />
    </EditDialog>
  )
}

/** "runs on Unraid" or "hosts Redis", from `itemId`'s point of view. */
function phrase(relation: RelationPublic, itemId: string) {
  const forward = relation.source.id === itemId
  return {
    verb: relationKinds[relation.kind][forward ? "label" : "inverse"],
    other: forward ? relation.target : relation.source,
  }
}

/** Relations of one asset or service with add, edit and remove. */
export function RelationList({ item }: { item: Ci }) {
  const { can } = useAuth()
  const confirm = useConfirm()
  const [dialog, setDialog] = useState<{ relation?: RelationPublic } | null>(
    null,
  )
  const relations = useQuery(
    assetsListRelationsOptions({ query: { item_id: item.id } }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteRelation({ path: { relation_id: id } }),
    "Relation removed",
  )
  const canWrite = can("assets:write")
  return (
    <div className="space-y-2">
      <QueryState
        pending={relations.isPending}
        error={relations.isError}
        loadingMessage="Loading relations…"
        errorMessage="Could not load relations."
        onRetry={() => void relations.refetch()}
      />
      {relations.data &&
        (relations.data.count ? (
          <ul className="divide-y rounded-md border text-sm">
            {relations.data.data.map((relation) => {
              const { verb, other } = phrase(relation, item.id)
              const Icon = ciIcon(other)
              return (
                <li key={relation.id} className="flex items-center gap-2 p-2">
                  <Icon
                    className="size-4 shrink-0 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <div className="min-w-0 flex-1">
                    <span className="text-muted-foreground">{verb} </span>
                    <CiLink item={other} />
                    {!relation.required && (
                      <Badge variant="secondary" className="ml-2">
                        optional
                      </Badge>
                    )}
                    {relation.note && (
                      <span className="block text-xs text-muted-foreground">
                        {relation.note}
                      </span>
                    )}
                  </div>
                  {canWrite && (
                    <RowActionsMenu
                      label={`Actions for relation to ${other.name}`}
                      actions={[
                        {
                          label: "Edit",
                          icon: <Pencil />,
                          onSelect: () => setDialog({ relation }),
                        },
                        {
                          label: "Remove",
                          icon: <Trash2 />,
                          destructive: true,
                          onSelect: async () => {
                            if (
                              await confirm({
                                title: `Remove “${verb} ${other.name}”?`,
                                confirmLabel: "Remove",
                                destructive: true,
                              })
                            )
                              remove.mutate(relation.id)
                          },
                        },
                      ]}
                    />
                  )}
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No relations yet.</p>
        ))}
      {canWrite && (
        <Button size="sm" variant="outline" onClick={() => setDialog({})}>
          <Plus /> Add relation
        </Button>
      )}
      {dialog && (
        <RelationDialog
          item={item}
          relation={dialog.relation}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}

/** Text list of what fails (or degrades) when `item` fails. */
export function ImpactList({ item }: { item: Ci }) {
  const impact = useQuery(
    assetsCmdbGraphOptions({ query: { focus_id: item.id, direction: "up" } }),
  )
  const affected = (impact.data?.nodes ?? []).filter(
    (node) => node.id !== item.id,
  )
  if (impact.isPending)
    return <p className="text-sm text-muted-foreground">Checking impact…</p>
  if (!affected.length)
    return (
      <p className="text-sm text-muted-foreground">
        Nothing depends on {item.name}.
      </p>
    )
  const hard = affected.filter((node) => node.hard)
  return (
    <div className="space-y-2 text-sm">
      <p>
        If {item.name} fails, {hard.length} of {affected.length} dependent items
        fail; the others run degraded.
      </p>
      <ul className="space-y-1">
        {affected.map((node) => (
          <li key={node.id} className="flex flex-wrap items-center gap-2">
            <Badge variant={node.hard ? "danger" : "warning"}>
              {node.hard ? "fails" : "degraded"}
            </Badge>
            <CiLink item={node} />
            <span className="text-muted-foreground">
              {[
                node.detail,
                node.depth && node.depth > 1
                  ? `${node.depth} steps away`
                  : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

const criticalityVariant = {
  low: "secondary",
  medium: "secondary",
  high: "warning",
  critical: "danger",
} as const

const statusText = (node: CiNode) =>
  node.type === "asset"
    ? (statusLabels[node.status as AssetStatus] ?? node.status)
    : node.status.charAt(0).toUpperCase() + node.status.slice(1)

/** Left border colour per item kind. */
const accents = {
  asset: "var(--chart-4)",
  business: "var(--chart-3)",
  application: "var(--chart-1)",
  technical: "var(--muted-foreground)",
} as const

function accentOf(node: CiNode) {
  if (node.type === "asset") return accents.asset
  if (node.detail?.startsWith("business")) return accents.business
  if (node.detail?.startsWith("application")) return accents.application
  return accents.technical
}

function statusOf(node: CiNode): GraphStatus {
  if (node.type === "service")
    return (
      ({ active: "ok", planned: "unknown", deprecated: "warn", retired: "off" }[
        node.status
      ] as GraphStatus | undefined) ?? "unknown"
    )
  return (
    (
      {
        in_use: "ok",
        ordered: "unknown",
        in_stock: "unknown",
        repair: "warn",
        retired: "off",
        disposed: "off",
      } as Record<string, GraphStatus>
    )[node.status] ?? "unknown"
  )
}

function toGraphNode(
  node: CiNode,
  tone?: GraphTone,
  parentId?: string,
): GraphNode {
  return {
    id: node.id,
    label: node.name,
    sublabel: [node.detail, statusText(node)].filter(Boolean).join(" · "),
    icon: ciIcon(node),
    variant: node.type === "asset" ? "muted" : "default",
    accent: accentOf(node),
    status: statusOf(node),
    parentId,
    badge:
      node.criticality === "high" || node.criticality === "critical" ? (
        <Badge variant={criticalityVariant[node.criticality]}>
          {node.criticality}
        </Badge>
      ) : undefined,
    tone,
  }
}

/** Line colour per relation kind (graph and legend). */
export const relationColors: Record<RelationKind, string> = {
  runs_on: "var(--muted-foreground)",
  depends_on: "var(--chart-1)",
  part_of: "var(--chart-3)",
  member_of: "var(--chart-3)",
  powered_by: "var(--chart-4)",
  routes_through: "var(--chart-2)",
  connected_to: "var(--chart-5)",
  backed_up_by: "var(--chart-5)",
}

/** Drawn from the dependent item (top) to its dependency (bottom). */
function toGraphEdge(relation: RelationPublic, tone?: GraphEdge["tone"]) {
  const forward = relation.dependent_id === relation.source.id
  const spec = relationKinds[relation.kind]
  return {
    id: relation.id,
    source: forward ? relation.source.id : relation.target.id,
    target: forward ? relation.target.id : relation.source.id,
    label: forward ? spec.label : spec.inverse,
    dashed: !relation.required,
    color: relationColors[relation.kind],
    tone,
  }
}

const environments = ["prod", "staging", "test", "dev"] as const

/**
 * Dependency graph: all services and related assets, or the items around
 * `focusId`. Click an item to highlight what fails when it fails; drag from
 * an item's lower dot onto another item to relate them; click a line to edit.
 * Services that run on an asset are drawn inside it (collapsible). The
 * toolbar filters kinds, assets and environments and finds an item; dragged
 * positions are remembered per view in this browser.
 */
export function CmdbGraph({
  focusId,
  onOpenService,
  className,
}: {
  focusId?: string
  /** Opens a service (default: navigate to the services tab). */
  onOpenService?: (id: string) => void
  className?: string
}) {
  const { can } = useAuth()
  const navigate = useNavigate()
  const [selected, setSelected] = useState<string | null>(null)
  const [hiddenKinds, setHiddenKinds] = useState<Set<RelationKind>>(new Set())
  const [showAssets, setShowAssets] = useState(true)
  const [grouped, setGrouped] = useState(true)
  const [environment, setEnvironment] = useState("")
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())
  const [search, setSearch] = useState("")
  const [centreOn, setCentreOn] = useState<string | undefined>()
  const [dialog, setDialog] = useState<{
    item: Ci
    other?: Ci
    relation?: RelationPublic
  } | null>(null)
  const graph = useQuery(
    assetsCmdbGraphOptions({
      query: focusId ? { focus_id: focusId, direction: "both" } : {},
    }),
  )
  const impact = useQuery({
    ...assetsCmdbGraphOptions({
      query: { focus_id: selected ?? "", direction: "up" },
    }),
    enabled: Boolean(selected),
  })
  const canWrite = can("assets:write")
  const allNodes = graph.data?.nodes ?? []
  const allRelations = graph.data?.relations ?? []
  const byId = new Map(allNodes.map((node) => [node.id, node]))
  // Filters: assets, environment (the focused item always stays).
  const nodes = allNodes.filter(
    (node) =>
      node.id === focusId ||
      ((showAssets || node.type !== "asset") &&
        (!environment ||
          node.type === "asset" ||
          (node.environment ?? "prod") === environment)),
  )
  const shown = new Set(nodes.map((node) => node.id))
  const relations = allRelations.filter(
    (relation) =>
      !hiddenKinds.has(relation.kind) &&
      shown.has(relation.source.id) &&
      shown.has(relation.target.id),
  )
  // Group: a service (or asset) that runs on an asset is drawn inside it.
  const parents = new Map<string, string>()
  if (grouped)
    for (const relation of allRelations) {
      if (relation.kind !== "runs_on" || relation.target.type !== "asset")
        continue
      if (!shown.has(relation.source.id) || !shown.has(relation.target.id))
        continue
      if (!parents.has(relation.source.id))
        parents.set(relation.source.id, relation.target.id)
    }
  const affected = new Map(
    selected && impact.data
      ? impact.data.nodes.map((node) => [node.id, node])
      : [],
  )
  const impactEdges = new Set(
    selected ? (impact.data?.relations ?? []).map((item) => item.id) : [],
  )
  const tone = (id: string): GraphTone | undefined => {
    if (!selected || !impact.data) return id === focusId ? "focus" : undefined
    if (id === selected) return "focus"
    const node = affected.get(id)
    return node ? (node.hard ? "strong" : "weak") : "dim"
  }
  const graphNodes = nodes.map((node) =>
    toGraphNode(node, tone(node.id), parents.get(node.id)),
  )
  const graphEdges = relations.map((relation) =>
    toGraphEdge(
      relation,
      !selected || !impact.data
        ? undefined
        : impactEdges.has(relation.id)
          ? "strong"
          : "dim",
    ),
  )
  const present = new Set(allRelations.map((relation) => relation.kind))
  const legend: GraphLegendItem[] = kindKeys
    .filter((kind) => present.has(kind))
    .map((kind) => ({
      label: relationKinds[kind].label,
      color: relationColors[kind],
      active: !hiddenKinds.has(kind),
      onToggle: () =>
        setHiddenKinds((previous) => {
          const next = new Set(previous)
          if (next.has(kind)) next.delete(kind)
          else next.add(kind)
          return next
        }),
    }))
  if (allRelations.some((relation) => !relation.required))
    legend.push({
      label: "optional",
      color: "var(--muted-foreground)",
      dashed: true,
    })
  const asCi = (id: string): Ci | undefined => {
    const node = byId.get(id)
    return node ? { id, type: node.type, name: node.name } : undefined
  }
  const open = (id: string) => {
    const node = byId.get(id)
    if (!node) return
    if (node.type === "asset")
      void navigate({ to: "/assets/$assetId", params: { assetId: id } })
    else if (onOpenService) onOpenService(id)
    else
      void navigate({ to: "/assets", search: { tab: "services", service: id } })
  }
  const find = (text: string) => {
    const wanted = text.trim().toLowerCase()
    if (!wanted) return
    const match =
      nodes.find((node) => node.name.toLowerCase() === wanted) ??
      nodes.find((node) => node.name.toLowerCase().includes(wanted))
    if (!match) return
    // A member of a collapsed group becomes visible first.
    const parent = parents.get(match.id)
    if (parent && collapsed.has(parent))
      setCollapsed((previous) => {
        const next = new Set(previous)
        next.delete(parent)
        return next
      })
    setSelected(match.id)
    setCentreOn(undefined)
    requestAnimationFrame(() => setCentreOn(match.id))
  }
  const current = selected ? byId.get(selected) : undefined
  const affectedCount = Math.max(0, affected.size - 1)
  const hardCount = [...affected.values()].filter(
    (node) => node.hard && node.id !== selected,
  ).length
  const listId = `cmdb-items-${focusId ?? "all"}`
  return (
    <div className="space-y-2">
      <QueryState
        pending={graph.isPending}
        error={graph.isError}
        loadingMessage="Loading dependencies…"
        errorMessage="Could not load the dependency graph."
        onRetry={() => void graph.refetch()}
      />
      {graph.data && (
        <>
          <div className="flex flex-wrap items-end gap-3 text-sm">
            <form
              className="space-y-1"
              onSubmit={(event) => {
                event.preventDefault()
                find(search)
              }}
            >
              <Label htmlFor={`${listId}-search`}>Find</Label>
              <Input
                id={`${listId}-search`}
                type="search"
                list={listId}
                className="w-48"
                placeholder="Name, then Enter"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value)
                  if (nodes.some((node) => node.name === event.target.value))
                    find(event.target.value)
                }}
              />
              <datalist id={listId}>
                {nodes.map((node) => (
                  <option key={node.id} value={node.name} />
                ))}
              </datalist>
            </form>
            <div className="space-y-1">
              <Label htmlFor={`${listId}-env`}>Environment</Label>
              <NativeSelect
                id={`${listId}-env`}
                value={environment}
                onChange={(event) => setEnvironment(event.target.value)}
              >
                <option value="">All</option>
                {environments.map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </NativeSelect>
            </div>
            <div className="flex items-center gap-2 pb-2">
              <Checkbox
                id={`${listId}-assets`}
                checked={showAssets}
                onCheckedChange={(value) => setShowAssets(value === true)}
              />
              <Label htmlFor={`${listId}-assets`} className="font-normal">
                Assets
              </Label>
            </div>
            <div className="flex items-center gap-2 pb-2">
              <Checkbox
                id={`${listId}-grouped`}
                checked={grouped}
                onCheckedChange={(value) => setGrouped(value === true)}
              />
              <Label htmlFor={`${listId}-grouped`} className="font-normal">
                Services inside their host
              </Label>
            </div>
          </div>
          <div className="flex min-h-9 flex-wrap items-center gap-2 text-sm">
            {current ? (
              <>
                <span>
                  If <strong>{current.name}</strong> fails:{" "}
                  {impact.isPending
                    ? "…"
                    : affectedCount
                      ? `${hardCount} items fail, ${affectedCount - hardCount} run degraded`
                      : "nothing else is affected"}
                </span>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => open(current.id)}
                >
                  Open
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setSelected(null)}
                >
                  <X /> Clear
                </Button>
              </>
            ) : (
              <span className="text-muted-foreground">
                Click an item to see what depends on it; click a kind in the
                legend to hide it.
                {canWrite &&
                  " Drag from the dot below an item onto another to relate them; click a line to edit it."}
              </span>
            )}
            {graph.data.truncated && (
              <span className="text-muted-foreground">
                The graph is too large and was cut off.
              </span>
            )}
          </div>
          {allNodes.length > (focusId ? 1 : 0) ? (
            <Graph
              label="Dependencies"
              layout="layers"
              legend={legend}
              collapsed={collapsed}
              onToggleGroup={(id) =>
                setCollapsed((previous) => {
                  const next = new Set(previous)
                  if (next.has(id)) next.delete(id)
                  else next.add(id)
                  return next
                })
              }
              storageKey={`cmdb:${focusId ?? "all"}:${grouped ? "grouped" : "flat"}`}
              focusId={centreOn}
              className={className}
              nodes={graphNodes}
              edges={graphEdges}
              onNodeClick={(id) =>
                setSelected((previous) => (previous === id ? null : id))
              }
              onEdgeClick={(id) => {
                const relation = allRelations.find((item) => item.id === id)
                const source = relation && asCi(relation.source.id)
                if (relation && source && canWrite)
                  setDialog({ item: source, relation })
              }}
              onConnect={
                canWrite
                  ? (source, target) => {
                      const item = asCi(source)
                      const other = asCi(target)
                      if (item && other) setDialog({ item, other })
                    }
                  : undefined
              }
            />
          ) : (
            <p className="text-sm text-muted-foreground">
              No relations yet. Add services and relate them to assets.
            </p>
          )}
        </>
      )}
      {dialog && (
        <RelationDialog
          item={dialog.item}
          other={dialog.other}
          relation={dialog.relation}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}
