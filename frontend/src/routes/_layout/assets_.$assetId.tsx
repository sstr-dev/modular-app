import { createFileRoute } from "@tanstack/react-router"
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
  staticData: { breadcrumb: "Asset" },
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

function Asset() {
  const { assetId } = Route.useParams()
  const { tab = "overview", ...filters } = Route.useSearch()
  return <AssetPage assetId={assetId} tab={tab} filters={filters} />
}
