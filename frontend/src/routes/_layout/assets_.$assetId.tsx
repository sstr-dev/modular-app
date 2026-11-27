import { useQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { assetsGetAssetOptions } from "@/client/@tanstack/react-query.gen"
import {
  type AssetFilters,
  parseAssetFilters,
} from "@/components/Assets/AssetList"
import {
  ASSET_TABS,
  AssetPage,
  type AssetTab,
} from "@/components/Assets/AssetPage"

type Search = AssetFilters & { tab?: AssetTab }

export const Route = createFileRoute("/_layout/assets_/$assetId")({
  staticData: {
    breadcrumb: <AssetBreadcrumb />,
    breadcrumbParent: { label: "Assets", to: "/assets" },
  },
  component: Asset,
  // The list filters travel along, for "All assets" and previous/next.
  validateSearch: (search: Record<string, unknown>): Search => ({
    ...parseAssetFilters(search),
    tab: ASSET_TABS.includes(search.tab as AssetTab)
      ? (search.tab as AssetTab)
      : undefined,
  }),
  head: () => ({ meta: [{ title: "Asset" }] }),
})

/** The asset's name (from the page's query) instead of a fixed "Asset". */
function AssetBreadcrumb() {
  const { assetId } = Route.useParams()
  const asset = useQuery(assetsGetAssetOptions({ path: { asset_id: assetId } }))
  return <>{asset.data?.name ?? "Asset"}</>
}

function Asset() {
  const { assetId } = Route.useParams()
  const { tab = "overview", ...filters } = Route.useSearch()
  return <AssetPage assetId={assetId} tab={tab} filters={filters} />
}
