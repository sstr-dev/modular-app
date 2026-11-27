import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import {
  ArrowRightLeft,
  Boxes,
  FileUp,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react"
import { useState } from "react"
import type { AssetPublic, AssetStatus } from "@/client"
import { AssetsService } from "@/client"
import { assetsListAssetsOptions } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { EmptyState } from "@/components/Common/EmptyState"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import { AssetDialog } from "./AssetDialog"
import { AssetStatusBadge, StatusDialog } from "./AssetLifecycle"
import {
  locationOptions,
  statusLabels,
  transitions,
  useAssetLookups,
  useAssetMutation,
} from "./common"
import { ExportMenu } from "./ExportMenu"
import { useVulnerabilitySummaries, VulnerabilityCounts } from "./HostInventory"
import { ImportDialog } from "./ImportDialog"
import { InventoryRecordButton, InventorySyncButton } from "./InventoryLinks"
import { UnrecordedNotice } from "./Links"
import { AssetThumb } from "./Thumbs"

export type AssetFilters = {
  q?: string
  type?: string
  status?: AssetStatus
  location?: string
  person?: string
  manufacturer?: string
  page?: number
}

export const PAGE_SIZE = 50

const text = (value: unknown) =>
  typeof value === "string" && value ? value.slice(0, 128) : undefined

/** List filters from URL search params (asset list and asset page). */
export function parseAssetFilters(
  search: Record<string, unknown>,
): AssetFilters {
  return {
    q: text(search.q),
    type: text(search.type),
    status:
      typeof search.status === "string" && search.status in statusLabels
        ? (search.status as AssetStatus)
        : undefined,
    location: text(search.location),
    person: text(search.person),
    manufacturer: text(search.manufacturer),
    page:
      Number.isInteger(search.page) && (search.page as number) > 0
        ? (search.page as number)
        : undefined,
  }
}

export function AssetList({
  filters,
  onFiltersChange,
}: {
  filters: AssetFilters
  /** Replaces the filters; the page resets unless given. */
  onFiltersChange: (filters: AssetFilters) => void
}) {
  const { can } = useAuth()
  const confirm = useConfirm()
  const { types, locations, people, companies } = useAssetLookups()
  const [search, setSearch] = useState(filters.q ?? "")
  const [editing, setEditing] = useState<AssetPublic | "new" | null>(null)
  const [statusFor, setStatusFor] = useState<AssetPublic | null>(null)
  const [importing, setImporting] = useState(false)
  const page = filters.page ?? 0
  const vulnerabilities = useVulnerabilitySummaries()
  const assets = useQuery({
    ...assetsListAssetsOptions({
      query: {
        q: filters.q || undefined,
        type_id: filters.type,
        status: filters.status,
        location_id: filters.location,
        person_id: filters.person,
        manufacturer_id: filters.manufacturer,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      },
    }),
    placeholderData: (previous) => previous,
  })
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteAsset({ path: { asset_id: id } }),
    "Asset deleted",
  )
  const set = (patch: AssetFilters) =>
    onFiltersChange({ ...filters, page: undefined, ...patch })
  const filtered = !!(
    filters.q ||
    filters.type ||
    filters.status ||
    filters.location ||
    filters.person ||
    filters.manufacturer
  )
  const canWrite = can("assets:write")
  const person = people.data?.data.find((item) => item.id === filters.person)
  const manufacturer = companies.data?.data.find(
    (item) => item.id === filters.manufacturer,
  )

  const columns: DataTableColumn<AssetPublic>[] = [
    {
      header: "Name",
      cell: ({ row }) => (
        <div className="flex min-w-48 items-center gap-3">
          <AssetThumb imageId={row.original.image_id} />
          <div className="min-w-0">
            <Link
              to="/assets/$assetId"
              params={{ assetId: row.original.id }}
              search={filters}
              className="font-medium underline-offset-4 hover:underline"
            >
              {row.original.name}
            </Link>
            {(row.original.asset_tag || row.original.serial_number) && (
              <div className="text-xs text-muted-foreground">
                {[row.original.asset_tag, row.original.serial_number]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
            )}
          </div>
        </div>
      ),
    },
    {
      header: "Type",
      cell: ({ row }) => (
        <div>
          {row.original.type_name}
          {row.original.model_name && (
            <div className="text-xs text-muted-foreground">
              {[row.original.manufacturer_name, row.original.model_name]
                .filter(Boolean)
                .join(" ")}
            </div>
          )}
        </div>
      ),
    },
    {
      header: "Status",
      cell: ({ row }) => <AssetStatusBadge status={row.original.status} />,
    },
    {
      header: "Location",
      cell: ({ row }) =>
        row.original.parent_name
          ? `in ${row.original.parent_name}`
          : (row.original.location_name ?? "—"),
    },
    {
      header: "Assigned to",
      cell: ({ row }) => row.original.person_name ?? "—",
    },
    ...(vulnerabilities.size
      ? [
          {
            header: "Vulnerabilities",
            cell: ({ row }) => (
              <VulnerabilityCounts
                summary={vulnerabilities.get(row.original.id)}
              />
            ),
          } satisfies DataTableColumn<AssetPublic>,
        ]
      : []),
    {
      id: "actions",
      header: () => <span className="sr-only">Actions</span>,
      cell: ({ row }) => (
        <RowActionsMenu
          label={`Actions for ${row.original.name}`}
          actions={[
            {
              label: "Edit",
              icon: <Pencil />,
              onSelect: () => setEditing(row.original),
              hidden: !canWrite,
            },
            {
              label: "Change status",
              icon: <ArrowRightLeft />,
              onSelect: () => setStatusFor(row.original),
              hidden: !canWrite || !transitions[row.original.status].length,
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
                      "The asset and its history are removed. Assets installed in it stay and are detached. Prefer the status “Disposed” to keep the record.",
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
      <UnrecordedNotice />
      <div className="flex flex-wrap items-end gap-3">
        <form
          className="space-y-1"
          onSubmit={(event) => {
            event.preventDefault()
            set({ q: search.trim() || undefined })
          }}
        >
          <Label htmlFor="asset-search">Search</Label>
          <Input
            id="asset-search"
            type="search"
            value={search}
            placeholder="Name, tag, serial, hostname"
            onChange={(event) => setSearch(event.target.value)}
            onBlur={() => {
              if ((search.trim() || undefined) !== filters.q)
                set({ q: search.trim() || undefined })
            }}
          />
        </form>
        <div className="space-y-1">
          <Label htmlFor="asset-filter-type">Type</Label>
          <NativeSelect
            id="asset-filter-type"
            value={filters.type ?? ""}
            onChange={(event) => set({ type: event.target.value || undefined })}
          >
            <option value="">All types</option>
            {(types.data?.data ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-1">
          <Label htmlFor="asset-filter-status">Status</Label>
          <NativeSelect
            id="asset-filter-status"
            value={filters.status ?? ""}
            onChange={(event) =>
              set({
                status: (event.target.value || undefined) as
                  | AssetStatus
                  | undefined,
              })
            }
          >
            <option value="">All statuses</option>
            {Object.entries(statusLabels).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="min-w-56 space-y-1">
          <Label htmlFor="asset-filter-location">Location</Label>
          <SearchableSelect
            id="asset-filter-location"
            value={filters.location ?? ""}
            onValueChange={(value) => set({ location: value || undefined })}
            options={locationOptions(
              locations.data?.data ?? [],
              "All locations",
            )}
            searchPlaceholder="Search locations…"
          />
        </div>
        {person && (
          <Button variant="outline" onClick={() => set({ person: undefined })}>
            Assigned to {person.display_name} ×
          </Button>
        )}
        {filters.manufacturer && (
          <Button
            variant="outline"
            onClick={() => set({ manufacturer: undefined })}
          >
            Made by {manufacturer?.name ?? "selected company"} ×
          </Button>
        )}
        <div className="ml-auto flex flex-wrap gap-2">
          <ExportMenu
            name="assets"
            fetch={async (format) =>
              (
                await AssetsService.exportAssets({
                  query: {
                    format,
                    q: filters.q || undefined,
                    type_id: filters.type,
                    status: filters.status,
                    location_id: filters.location,
                    person_id: filters.person,
                    manufacturer_id: filters.manufacturer,
                  },
                  responseType: "blob",
                })
              ).data
            }
          />
          {canWrite && (
            <Button variant="outline" onClick={() => setImporting(true)}>
              <FileUp /> Import
            </Button>
          )}
          {canWrite && <InventorySyncButton />}
          {canWrite && <InventoryRecordButton />}
          {canWrite && (
            <Button onClick={() => setEditing("new")}>
              <Plus /> New asset
            </Button>
          )}
        </div>
      </div>
      <QueryState
        pending={assets.isPending}
        error={assets.isError}
        loadingMessage="Loading assets…"
        errorMessage="Could not load assets."
        onRetry={() => void assets.refetch()}
        skeleton="table"
      />
      {assets.data &&
        (assets.data.count === 0 && !filtered ? (
          <EmptyState
            icon={Boxes}
            title="No assets yet"
            description={
              types.data?.count
                ? "Add devices, peripherals and infrastructure to track them through their lifecycle."
                : "Create an asset type first (tab “Types & models”), then add assets."
            }
            action={
              canWrite && types.data?.count ? (
                <Button onClick={() => setEditing("new")}>
                  <Plus /> New asset
                </Button>
              ) : undefined
            }
          />
        ) : (
          <>
            <DataTable
              columns={columns}
              data={assets.data.data}
              manualPagination
              emptyMessage="No asset matches the filters."
            />
            <Pager
              page={page}
              onPageChange={(next) =>
                onFiltersChange({ ...filters, page: next || undefined })
              }
              count={assets.data.count}
              pageSize={PAGE_SIZE}
              noun="assets"
              hideWhenSinglePage
              busy={assets.isFetching}
            />
          </>
        ))}
      {editing && (
        <AssetDialog
          asset={editing === "new" ? undefined : editing}
          defaults={{ type_id: filters.type, location_id: filters.location }}
          onClose={() => setEditing(null)}
          onSaved={() => setEditing(null)}
        />
      )}
      {importing && <ImportDialog onClose={() => setImporting(false)} />}
      {statusFor && (
        <StatusDialog asset={statusFor} onClose={() => setStatusFor(null)} />
      )}
    </div>
  )
}
