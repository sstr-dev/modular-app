import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRightLeft,
  ChevronLeft,
  ChevronRight,
  Info,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react"
import { type ReactNode, useEffect, useState } from "react"
import { type AssetPublic, AssetsService } from "@/client"
import {
  assetsCmdbGraphOptions,
  assetsGetAssetOptions,
  assetsListAssetsOptions,
  assetsListContractsOptions,
  assetsListImagesOptions,
  assetsListLicensesOptions,
  assetsListLinksOptions,
  assetsListRelationsOptions,
  assetsListTargetDocumentsOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { QueryState } from "@/components/Common/QueryState"
import { MaintenanceTasks } from "@/components/Maintenance/MaintenanceTasks"
import { formatMoney } from "@/components/Printers/Costs/format"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"
import { cn } from "@/lib/utils"
import { AssetDialog, type AssetSection } from "./AssetDialog"
import { AssetHistory, AssetStatusBadge, StatusDialog } from "./AssetLifecycle"
import { type AssetFilters, PAGE_SIZE } from "./AssetList"
import { CoveringContracts } from "./Contracts"
import {
  ownershipLabels,
  transitions,
  useAssetLookups,
  useAssetMutation,
} from "./common"
import { DocumentList } from "./Documents"
import { ExtraFieldsView } from "./ExtraFields"
import { HostInventory, hostLinks } from "./HostInventory"
import { ImageGallery } from "./Images"
import { AssignedLicenses } from "./Licenses"
import { LinkedObjects } from "./Links"
import { CmdbGraph, ImpactList, RelationList } from "./Relations"
import { AssetThumb } from "./Thumbs"

export const ASSET_TABS = [
  "overview",
  "details",
  "files",
  "dependencies",
  "licenses",
  "security",
  "maintenance",
  "history",
] as const
export type AssetTab = (typeof ASSET_TABS)[number]

/** Days before a date counts as "soon" (matches ASSET_REMINDER_DAYS). */
const SOON_DAYS = 30

const date = (value: string | null | undefined) =>
  value ? new Date(`${value}T00:00:00`).toLocaleDateString() : "—"

const daysUntil = (value: string) =>
  Math.round(
    (new Date(`${value}T00:00:00`).getTime() -
      new Date(new Date().toDateString()).getTime()) /
      86_400_000,
  )

function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="break-words">{value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Card; with `onEdit` a pencil switches it to an inline form (`editing`). */
function Section({
  title,
  children,
  onEdit,
  editing,
  className,
}: {
  title: string
  children: ReactNode
  onEdit?: () => void
  editing?: ReactNode
  className?: string
}) {
  return (
    <section
      className={cardVariants({ className: cn("space-y-3 p-4", className) })}
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-medium">{title}</h2>
        {onEdit && !editing && (
          <Button
            variant="ghost"
            size="icon"
            className="size-7"
            aria-label={`Edit ${title.toLowerCase()}`}
            title={`Edit ${title.toLowerCase()}`}
            onClick={onEdit}
          >
            <Pencil />
          </Button>
        )}
      </div>
      {editing ?? children}
    </section>
  )
}

/** Neighbours of the asset in the list it was opened from (same filters). */
function useNeighbours(assetId: string, filters: AssetFilters) {
  const page = filters.page ?? 0
  const skip = Math.max(0, page * PAGE_SIZE - 1)
  const window = useQuery(
    assetsListAssetsOptions({
      query: {
        q: filters.q || undefined,
        type_id: filters.type,
        status: filters.status,
        location_id: filters.location,
        person_id: filters.person,
        manufacturer_id: filters.manufacturer,
        skip,
        limit: PAGE_SIZE + 2,
      },
    }),
  )
  const items = window.data?.data ?? []
  const index = items.findIndex((item) => item.id === assetId)
  const at = (offset: number) => {
    const item = index >= 0 ? items[index + offset] : undefined
    if (!item) return undefined
    const absolute = skip + index + offset
    const targetPage = Math.floor(absolute / PAGE_SIZE)
    return {
      id: item.id,
      name: item.name,
      filters: { ...filters, page: targetPage || undefined },
    }
  }
  return {
    previous: at(-1),
    next: at(1),
    position: index >= 0 ? skip + index + 1 : undefined,
    total: window.data?.count,
  }
}

const editableTarget = (target: EventTarget | null) =>
  target instanceof HTMLElement &&
  (target.isContentEditable ||
    ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))

/** Warnings and hints shown under the title. */
function AssetAlerts({ asset }: { asset: AssetPublic }) {
  const contracts = useQuery(
    assetsListContractsOptions({ query: { asset_id: asset.id, limit: 50 } }),
  )
  const links = useQuery(
    assetsListLinksOptions({ query: { asset_id: asset.id } }),
  )
  const impact = useQuery(
    assetsCmdbGraphOptions({ query: { focus_id: asset.id, direction: "up" } }),
  )
  const alerts: { tone: "danger" | "warning" | "info"; text: string }[] = []
  const active = !["retired", "disposed"].includes(asset.status)
  if (asset.warranty_end_date && active) {
    const days = daysUntil(asset.warranty_end_date)
    if (days < 0) alerts.push({ tone: "info", text: "Warranty expired" })
    else if (days <= SOON_DAYS)
      alerts.push({ tone: "warning", text: `Warranty ends in ${days} days` })
  }
  for (const contract of contracts.data?.data ?? []) {
    if (contract.status !== "active" || !contract.notice_date) continue
    const days = daysUntil(contract.notice_date)
    if (days >= 0 && days <= SOON_DAYS)
      alerts.push({
        tone: "warning",
        text: `Notice for ${contract.name} by ${date(contract.notice_date)}`,
      })
  }
  for (const link of links.data?.data ?? []) {
    if (link.missing)
      alerts.push({ tone: "danger", text: `Linked ${link.name} was deleted` })
    else if (link.details && !link.details.active)
      alerts.push({ tone: "warning", text: `${link.name} is inactive` })
  }
  const dependents = Math.max(0, (impact.data?.nodes.length ?? 1) - 1)
  if (dependents)
    alerts.push({
      tone: "info",
      text: `${dependents} item${dependents === 1 ? "" : "s"} depend${dependents === 1 ? "s" : ""} on this asset`,
    })
  if (!alerts.length) return null
  return (
    <ul className="flex flex-wrap gap-2" aria-label="Notices">
      {alerts.map((alert) => (
        <li key={alert.text}>
          <Badge variant={alert.tone} className="gap-1">
            {alert.tone === "info" ? (
              <Info className="size-3" aria-hidden="true" />
            ) : (
              <AlertTriangle className="size-3" aria-hidden="true" />
            )}
            {alert.text}
          </Badge>
        </li>
      ))}
    </ul>
  )
}

/** Counts for the tab labels (small list queries, shared with the tabs). */
function useTabCounts(assetId: string) {
  const images = useQuery(
    assetsListImagesOptions({
      path: { target: "asset", target_id: assetId },
    }),
  )
  const documents = useQuery(
    assetsListTargetDocumentsOptions({
      path: { target: "asset", target_id: assetId },
    }),
  )
  const relations = useQuery(
    assetsListRelationsOptions({ query: { item_id: assetId } }),
  )
  const children = useQuery(
    assetsListAssetsOptions({ query: { parent_id: assetId, limit: 200 } }),
  )
  const links = useQuery(
    assetsListLinksOptions({ query: { asset_id: assetId } }),
  )
  const licenses = useQuery(
    assetsListLicensesOptions({ query: { asset_id: assetId, limit: 200 } }),
  )
  const contracts = useQuery(
    assetsListContractsOptions({ query: { asset_id: assetId, limit: 200 } }),
  )
  const own = (images.data?.data ?? []).filter((item) => !item.inherited)
  return {
    files: own.length + (documents.data?.data.length ?? 0),
    dependencies:
      (relations.data?.count ?? 0) +
      (children.data?.count ?? 0) +
      (links.data?.count ?? 0),
    licenses: (licenses.data?.count ?? 0) + (contracts.data?.count ?? 0),
    children,
    hosts: hostLinks(links.data?.data ?? []),
  }
}

function TabLabel({ label, count }: { label: string; count?: number }) {
  return (
    <>
      {label}
      {count ? (
        <span className="ml-1 rounded-full bg-muted px-1.5 text-xs tabular-nums text-muted-foreground">
          {count}
        </span>
      ) : null}
    </>
  )
}

/**
 * Asset page: header with key facts and notices, tabs (kept in the URL, so
 * back/forward and links work without reloading), cards edited in place,
 * previous/next within the list the asset was opened from (also with the
 * keys K and J).
 */
export function AssetPage({
  assetId,
  tab,
  filters,
}: {
  assetId: string
  tab: AssetTab
  filters: AssetFilters
}) {
  const { can } = useAuth()
  const confirm = useConfirm()
  const navigate = useNavigate()
  const [dialog, setDialog] = useState<"edit" | "status" | "child" | null>(null)
  const [editing, setEditing] = useState<AssetSection | null>(null)
  const asset = useQuery(assetsGetAssetOptions({ path: { asset_id: assetId } }))
  const { types, companies } = useAssetLookups()
  const neighbours = useNeighbours(assetId, filters)
  const counts = useTabCounts(assetId)
  const remove = useAssetMutation(
    () => AssetsService.deleteAsset({ path: { asset_id: assetId } }),
    "Asset deleted",
    () => void navigate({ to: "/assets", search: filters }),
  )
  const data = asset.data
  const type = types.data?.data.find((item) => item.id === data?.type_id)
  const supplier = companies.data?.data.find(
    (item) => item.id === data?.supplier_id,
  )
  const canWrite = can("assets:write")
  const setTab = (next: AssetTab) =>
    void navigate({
      to: "/assets/$assetId",
      params: { assetId },
      search: { ...filters, tab: next === "overview" ? undefined : next },
      replace: true,
    })
  const go = (target?: { id: string; filters: AssetFilters }) => {
    if (!target) return
    setEditing(null)
    void navigate({
      to: "/assets/$assetId",
      params: { assetId: target.id },
      search: { ...target.filters, tab: tab === "overview" ? undefined : tab },
    })
  }
  // Leave an open inline form when another asset is shown.
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset on asset change only
  useEffect(() => setEditing(null), [assetId])
  // K / J: previous / next asset (not while typing or in a dialog).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey) return
      if (
        editableTarget(event.target) ||
        document.querySelector('[role="dialog"]')
      )
        return
      if (event.key === "k") go(neighbours.previous)
      if (event.key === "j") go(neighbours.next)
    }
    document.addEventListener("keydown", onKey)
    return () => document.removeEventListener("keydown", onKey)
  })

  const inlineForm = (section: AssetSection) =>
    data && editing === section ? (
      <AssetDialog
        key={`${data.id}-${section}`}
        inline
        asset={data}
        section={section}
        onClose={() => setEditing(null)}
        onSaved={() => setEditing(null)}
      />
    ) : undefined
  const editable = (section: AssetSection) =>
    canWrite ? () => setEditing(section) : undefined

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="ghost" size="sm" asChild>
          <Link to="/assets" search={filters}>
            <ArrowLeft /> All assets
          </Link>
        </Button>
        {(neighbours.previous || neighbours.next) && (
          <nav aria-label="Browse assets" className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              disabled={!neighbours.previous}
              title={
                neighbours.previous
                  ? `Previous: ${neighbours.previous.name} (K)`
                  : undefined
              }
              onClick={() => go(neighbours.previous)}
            >
              <ChevronLeft /> Previous
            </Button>
            {neighbours.position && neighbours.total != null && (
              <span className="text-sm tabular-nums text-muted-foreground">
                {neighbours.position} / {neighbours.total}
              </span>
            )}
            <Button
              variant="ghost"
              size="sm"
              disabled={!neighbours.next}
              title={
                neighbours.next
                  ? `Next: ${neighbours.next.name} (J)`
                  : undefined
              }
              onClick={() => go(neighbours.next)}
            >
              Next <ChevronRight />
            </Button>
          </nav>
        )}
      </div>
      <QueryState
        pending={asset.isPending}
        error={asset.isError}
        loadingMessage="Loading asset…"
        errorMessage="Could not load the asset."
        onRetry={() => void asset.refetch()}
      />
      {data && (
        <>
          {/* Not a PageHeader: the layout hides page titles behind the
              breadcrumb, which only says "Asset". */}
          <header className="flex flex-wrap items-start gap-4">
            <button
              type="button"
              className="shrink-0 rounded-md focus-visible:ring-2 focus-visible:ring-ring"
              aria-label="Show images"
              onClick={() => setTab("files")}
            >
              <AssetThumb
                imageId={data.image_id}
                className="size-16 sm:size-20"
              />
            </button>
            <div className="min-w-0 flex-1 space-y-2">
              <div>
                <h1 className="flex flex-wrap items-center gap-2 text-xl font-semibold">
                  <span className="break-words">{data.name}</span>
                  <AssetStatusBadge status={data.status} />
                </h1>
                <p className="text-sm text-muted-foreground">
                  {[
                    data.type_name,
                    [data.manufacturer_name, data.model_name]
                      .filter(Boolean)
                      .join(" "),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
              <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
                {(
                  [
                    ["Location", data.location_name],
                    ["Assigned to", data.person_name],
                    ["Asset tag", data.asset_tag],
                    ["Serial", data.serial_number],
                    ["Host", data.hostname],
                  ] as const
                )
                  .filter(([, value]) => value)
                  .map(([label, value]) => (
                    <div key={label} className="flex gap-1">
                      <dt className="text-muted-foreground">{label}:</dt>
                      <dd className="break-all">{value}</dd>
                    </div>
                  ))}
              </dl>
              <AssetAlerts asset={data} />
            </div>
            <div className="flex flex-wrap gap-2">
              {canWrite && (
                <Button variant="outline" onClick={() => setDialog("edit")}>
                  <Pencil /> Edit
                </Button>
              )}
              {canWrite && transitions[data.status].length > 0 && (
                <Button variant="outline" onClick={() => setDialog("status")}>
                  <ArrowRightLeft /> Change status
                </Button>
              )}
              {can("assets:manage") && (
                <Button
                  variant="outline"
                  onClick={async () => {
                    if (
                      await confirm({
                        title: `Delete ${data.name}?`,
                        description:
                          "The asset and its history are removed. Prefer the status “Disposed” to keep the record.",
                        confirmLabel: "Delete",
                        destructive: true,
                      })
                    )
                      remove.mutate(undefined)
                  }}
                >
                  <Trash2 /> Delete
                </Button>
              )}
            </div>
          </header>
          <Tabs value={tab} onValueChange={(next) => setTab(next as AssetTab)}>
            <div className="-mx-1 overflow-x-auto px-1 pb-1">
              <TabsList className="w-max">
                <TabsTrigger value="overview">Overview</TabsTrigger>
                <TabsTrigger value="details">Details</TabsTrigger>
                <TabsTrigger value="files">
                  <TabLabel label="Files" count={counts.files} />
                </TabsTrigger>
                <TabsTrigger value="dependencies">
                  <TabLabel label="Dependencies" count={counts.dependencies} />
                </TabsTrigger>
                <TabsTrigger value="licenses">
                  <TabLabel
                    label="Licenses & contracts"
                    count={counts.licenses}
                  />
                </TabsTrigger>
                {counts.hosts.length > 0 && (
                  <TabsTrigger value="security">
                    Software &amp; security
                  </TabsTrigger>
                )}
                <TabsTrigger value="maintenance">Maintenance</TabsTrigger>
                <TabsTrigger value="history">History</TabsTrigger>
              </TabsList>
            </div>

            <TabsContent value="overview" className="pt-2">
              <div className="grid gap-4 lg:grid-cols-2">
                <Section
                  title="General"
                  onEdit={editable("general")}
                  editing={inlineForm("general")}
                >
                  <Facts
                    items={[
                      [
                        "Manufacturer",
                        data.manufacturer_id ? (
                          <Link
                            key="manufacturer"
                            to="/assets"
                            search={{ manufacturer: data.manufacturer_id }}
                            className="underline-offset-4 hover:underline"
                          >
                            {data.manufacturer_name}
                          </Link>
                        ) : data.manufacturer_name ? (
                          `${data.manufacturer_name} (from model)`
                        ) : null,
                      ],
                      [
                        "Location",
                        data.location_id ? (
                          <Link
                            key="location"
                            to="/assets"
                            search={{ location: data.location_id }}
                            className="underline-offset-4 hover:underline"
                          >
                            {data.location_name}
                          </Link>
                        ) : null,
                      ],
                      [
                        "Installed in",
                        data.parent_id ? (
                          <Link
                            key="parent"
                            to="/assets/$assetId"
                            params={{ assetId: data.parent_id }}
                            className="underline-offset-4 hover:underline"
                          >
                            {data.parent_name}
                          </Link>
                        ) : null,
                      ],
                      ["Assigned to", data.person_name],
                      ["Ownership", ownershipLabels[data.ownership]],
                      ["Warranty until", date(data.warranty_end_date)],
                    ]}
                  />
                  {data.notes && (
                    <p className="whitespace-pre-wrap text-sm">{data.notes}</p>
                  )}
                </Section>
                <Section title="Recent activity">
                  <AssetHistory
                    assetId={assetId}
                    canWrite={canWrite}
                    limit={5}
                    onShowAll={() => setTab("history")}
                  />
                </Section>
              </div>
            </TabsContent>

            <TabsContent value="details" className="pt-2">
              <div className="grid gap-4 lg:grid-cols-2">
                <Section
                  title="Purchase & dates"
                  onEdit={editable("purchase")}
                  editing={inlineForm("purchase")}
                >
                  <Facts
                    items={[
                      ["Supplier", supplier?.name],
                      ["Order number", data.order_number],
                      ["Purchase date", date(data.purchase_date)],
                      [
                        "Purchase price (net)",
                        data.purchase_price != null
                          ? formatMoney(data.purchase_price, data.currency)
                          : null,
                      ],
                      ["Warranty until", date(data.warranty_end_date)],
                      ["In service since", date(data.in_service_date)],
                      ["Retired on", date(data.retired_date)],
                    ]}
                  />
                </Section>
                {type && type.field_definitions.length > 0 ? (
                  <Section
                    title={`${type.name} fields`}
                    onEdit={editable("custom")}
                    editing={inlineForm("custom")}
                  >
                    <ExtraFieldsView
                      definitions={type.field_definitions}
                      values={data.extra_fields}
                    />
                  </Section>
                ) : (
                  <Section title="Custom fields">
                    <p className="text-sm text-muted-foreground">
                      The type {data.type_name} has no custom fields
                      {can("assets:manage")
                        ? "; add them under Types & models."
                        : "."}
                    </p>
                  </Section>
                )}
              </div>
            </TabsContent>

            <TabsContent value="files" className="pt-2">
              <div className="grid gap-4 lg:grid-cols-2">
                <Section title="Images">
                  <ImageGallery
                    target="asset"
                    targetId={assetId}
                    canWrite={canWrite}
                  />
                </Section>
                <Section title="Documents">
                  <DocumentList
                    target="asset"
                    targetId={assetId}
                    canWrite={canWrite}
                  />
                </Section>
              </div>
            </TabsContent>

            <TabsContent value="dependencies" className="space-y-4 pt-2">
              <div className="grid gap-4 lg:grid-cols-2">
                <Section title="Relations">
                  <RelationList
                    item={{ id: assetId, type: "asset", name: data.name }}
                  />
                </Section>
                <Section title="Impact">
                  <ImpactList
                    item={{ id: assetId, type: "asset", name: data.name }}
                  />
                </Section>
                <Section title="Installed assets">
                  {counts.children.data?.count ? (
                    <ul className="space-y-1 text-sm">
                      {counts.children.data.data.map((child) => (
                        <li key={child.id} className="flex items-center gap-2">
                          <Link
                            to="/assets/$assetId"
                            params={{ assetId: child.id }}
                            className="underline-offset-4 hover:underline"
                          >
                            {child.name}
                          </Link>
                          <span className="text-muted-foreground">
                            {child.type_name}
                          </span>
                          <AssetStatusBadge status={child.status} />
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-sm text-muted-foreground">
                      Nothing is installed in this asset.
                    </p>
                  )}
                  {canWrite && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setDialog("child")}
                    >
                      <Plus /> Add asset inside
                    </Button>
                  )}
                </Section>
                <Section title="Linked objects">
                  <LinkedObjects assetId={assetId} />
                </Section>
              </div>
              <Section title="Dependency graph">
                <CmdbGraph focusId={assetId} className="h-[60vh]" />
              </Section>
            </TabsContent>

            <TabsContent value="security" className="pt-2">
              {counts.hosts.length > 0 ? (
                <HostInventory links={counts.hosts} />
              ) : (
                <p className="text-sm text-muted-foreground">
                  No linked host with inventory data (e.g. a Wazuh agent).
                </p>
              )}
            </TabsContent>

            <TabsContent value="licenses" className="pt-2">
              <div className="grid gap-4 lg:grid-cols-2">
                <Section title="Licenses">
                  <AssignedLicenses assetId={assetId} />
                </Section>
                <Section title="Contracts">
                  <CoveringContracts assetId={assetId} />
                </Section>
              </div>
            </TabsContent>

            <TabsContent value="maintenance" className="pt-2">
              <MaintenanceTasks subject={{ kind: "asset", id: assetId }} />
            </TabsContent>

            <TabsContent value="history" className="pt-2">
              <Section title="History">
                <AssetHistory assetId={assetId} canWrite={canWrite} />
              </Section>
            </TabsContent>
          </Tabs>

          {dialog === "edit" && (
            <AssetDialog
              asset={data}
              onClose={() => setDialog(null)}
              onSaved={() => setDialog(null)}
            />
          )}
          {dialog === "child" && (
            <AssetDialog
              defaults={{
                parent_id: data.id,
                location_id: data.location_id ?? undefined,
              }}
              onClose={() => setDialog(null)}
              onSaved={() => setDialog(null)}
            />
          )}
          {dialog === "status" && (
            <StatusDialog asset={data} onClose={() => setDialog(null)} />
          )}
        </>
      )}
    </div>
  )
}
