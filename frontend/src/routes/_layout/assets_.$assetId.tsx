import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { ArrowLeft, ArrowRightLeft, Pencil, Plus, Trash2 } from "lucide-react"
import type { ReactNode } from "react"
import { useState } from "react"
import { AssetsService } from "@/client"
import {
  assetsGetAssetOptions,
  assetsListAssetsOptions,
} from "@/client/@tanstack/react-query.gen"
import { AssetDialog } from "@/components/Assets/AssetDialog"
import {
  AssetHistory,
  AssetStatusBadge,
  StatusDialog,
} from "@/components/Assets/AssetLifecycle"
import { CoveringContracts } from "@/components/Assets/Contracts"
import {
  ownershipLabels,
  transitions,
  useAssetLookups,
  useAssetMutation,
} from "@/components/Assets/common"
import { DocumentList } from "@/components/Assets/Documents"
import { formatExtraValue } from "@/components/Assets/ExtraFields"
import { ImageGallery } from "@/components/Assets/Images"
import { AssignedLicenses } from "@/components/Assets/Licenses"
import { LinkedObjects } from "@/components/Assets/Links"
import {
  CmdbGraph,
  ImpactList,
  RelationList,
} from "@/components/Assets/Relations"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { QueryState } from "@/components/Common/QueryState"
import { formatMoney } from "@/components/Printers/Costs/format"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/assets_/$assetId")({
  staticData: { breadcrumb: "Asset" },
  component: AssetPage,
  head: () => ({ meta: [{ title: "Asset" }] }),
})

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

const date = (value: string | null) =>
  value ? new Date(`${value}T00:00:00`).toLocaleDateString() : "—"

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={cardVariants({ className: "space-y-3 p-4" })}>
      <h2 className="font-medium">{title}</h2>
      {children}
    </section>
  )
}

function AssetPage() {
  const { assetId } = Route.useParams()
  const { can } = useAuth()
  const confirm = useConfirm()
  const navigate = Route.useNavigate()
  const [dialog, setDialog] = useState<"edit" | "status" | "child" | null>(null)
  const asset = useQuery(assetsGetAssetOptions({ path: { asset_id: assetId } }))
  const children = useQuery(
    assetsListAssetsOptions({ query: { parent_id: assetId, limit: 200 } }),
  )
  const { types, companies } = useAssetLookups()
  const remove = useAssetMutation(
    () => AssetsService.deleteAsset({ path: { asset_id: assetId } }),
    "Asset deleted",
    () => void navigate({ to: "/assets" }),
  )
  const data = asset.data
  const type = types.data?.data.find((item) => item.id === data?.type_id)
  const supplier = companies.data?.data.find(
    (item) => item.id === data?.supplier_id,
  )
  const canWrite = can("assets:write")

  return (
    <div className="space-y-6">
      <Button variant="ghost" size="sm" asChild>
        <Link to="/assets">
          <ArrowLeft /> All assets
        </Link>
      </Button>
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
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h1 className="flex flex-wrap items-center gap-2 text-xl font-semibold">
                {data.name} <AssetStatusBadge status={data.status} />
              </h1>
              <p className="text-sm text-muted-foreground">
                {[
                  data.type_name,
                  [data.manufacturer_name, data.model_name]
                    .filter(Boolean)
                    .join(" "),
                  data.asset_tag,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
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
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            <div className="space-y-4">
              <Section title="Images">
                <ImageGallery
                  target="asset"
                  targetId={assetId}
                  canWrite={canWrite}
                />
              </Section>
              <Section title="General">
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
                    ["Serial number", data.serial_number],
                    ["Hostname", data.hostname],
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
                  ]}
                />
                {data.notes && (
                  <p className="whitespace-pre-wrap text-sm">{data.notes}</p>
                )}
              </Section>
              <Section title="Purchase & dates">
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
              {type && type.field_definitions.length > 0 && (
                <Section title={`${type.name} fields`}>
                  <Facts
                    items={type.field_definitions.map((definition) => [
                      definition.label,
                      definition.type === "url" &&
                      typeof data.extra_fields[definition.key] === "string" ? (
                        <a
                          key={definition.key}
                          href={data.extra_fields[definition.key] as string}
                          target="_blank"
                          rel="noreferrer"
                          className="underline-offset-4 hover:underline"
                        >
                          {data.extra_fields[definition.key] as string}
                        </a>
                      ) : (
                        formatExtraValue(
                          definition,
                          data.extra_fields[definition.key],
                        )
                      ),
                    ])}
                  />
                </Section>
              )}
              <Section title="Documents">
                <DocumentList
                  target="asset"
                  targetId={assetId}
                  canWrite={canWrite}
                />
              </Section>
              <Section title="Licenses">
                <AssignedLicenses assetId={assetId} />
              </Section>
              <Section title="Contracts">
                <CoveringContracts assetId={assetId} />
              </Section>
              <Section title="Linked printer or station">
                <LinkedObjects assetId={assetId} />
              </Section>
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
                {children.data?.count ? (
                  <ul className="space-y-1 text-sm">
                    {children.data.data.map((child) => (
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
            </div>
            <Section title="History">
              <AssetHistory assetId={assetId} canWrite={canWrite} />
            </Section>
          </div>
          <Section title="Dependencies">
            <CmdbGraph focusId={assetId} className="h-[60vh]" />
          </Section>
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
