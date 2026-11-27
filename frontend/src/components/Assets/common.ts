import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import type {
  AssetStatus,
  FieldDefinition_Output,
  FieldSetPublic,
  LocationPublic,
} from "@/client"
import {
  assetsCmdbGraphQueryKey,
  assetsConsumableCategoriesQueryKey,
  assetsGetAssetQueryKey,
  assetsGetCompanyQueryKey,
  assetsGetConsumableQueryKey,
  assetsGetContractQueryKey,
  assetsGetFieldSetOptions,
  assetsGetFieldSetQueryKey,
  assetsGetLicenseQueryKey,
  assetsGetServiceQueryKey,
  assetsLinkCandidatesQueryKey,
  assetsListAssetsQueryKey,
  assetsListAssignmentsQueryKey,
  assetsListCompaniesOptions,
  assetsListCompaniesQueryKey,
  assetsListConsumablesQueryKey,
  assetsListContractsQueryKey,
  assetsListDocumentsQueryKey,
  assetsListEventsQueryKey,
  assetsListImagesQueryKey,
  assetsListLicensesQueryKey,
  assetsListLinksQueryKey,
  assetsListLocationsOptions,
  assetsListLocationsQueryKey,
  assetsListModelsQueryKey,
  assetsListMovementsQueryKey,
  assetsListPeopleOptions,
  assetsListPeopleQueryKey,
  assetsListProductsQueryKey,
  assetsListRelationsQueryKey,
  assetsListServicesQueryKey,
  assetsListTargetDocumentsQueryKey,
  assetsListTypesOptions,
  assetsListTypesQueryKey,
  assetsLookupLinkQueryKey,
  assetsSearchInventoryQueryKey,
  assetsSearchPaperlessQueryKey,
  assetsServiceCatalogQueryKey,
} from "@/client/@tanstack/react-query.gen"
import type { GraphStatus } from "@/components/Common/Graph"
import type { SearchableOption } from "@/components/Common/SearchableSelect"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

export type FieldDefinition = FieldDefinition_Output
export type ExtraFields = Record<string, unknown>

export const statusLabels: Record<AssetStatus, string> = {
  ordered: "Ordered",
  in_stock: "In stock",
  in_use: "In use",
  repair: "Repair",
  retired: "Retired",
  disposed: "Disposed",
}

export const statusVariant = (status: AssetStatus) =>
  (
    ({
      ordered: "info",
      in_stock: "secondary",
      in_use: "success",
      repair: "warning",
      retired: "secondary",
      disposed: "danger",
    }) as const
  )[status]

/** Status dot of an asset in graphs. */
export const assetGraphStatus = (status: string): GraphStatus =>
  (
    ({
      in_use: "ok",
      ordered: "unknown",
      in_stock: "unknown",
      repair: "warn",
      retired: "off",
      disposed: "off",
    }) as Record<string, GraphStatus>
  )[status] ?? "unknown"

/** Mirrors `TRANSITIONS` in backend/app/modules/assets/lifecycle.py. */
export const transitions: Record<AssetStatus, AssetStatus[]> = {
  ordered: ["in_stock", "in_use", "retired"],
  in_stock: ["in_use", "repair", "retired"],
  in_use: ["in_stock", "repair", "retired"],
  repair: ["in_stock", "in_use", "retired"],
  retired: ["in_stock", "disposed"],
  disposed: [],
}

export const ownershipLabels = {
  owned: "Owned",
  leased: "Leased",
  rented: "Rented",
  cloud: "Cloud",
} as const

export const locationKinds = {
  site: "Site",
  building: "Building",
  room: "Room",
  rack: "Rack",
  shelf: "Shelf",
  datacenter: "Data center",
  other: "Other",
} as const

export const typeCategories = {
  computer: "Computer",
  virtual: "Virtual machine",
  peripheral: "Peripheral",
  network: "Network",
  iot: "IoT device",
  enclosure: "Enclosure",
  other: "Other",
} as const

export const companyRoles = {
  manufacturer: "Manufacturer",
  supplier: "Supplier",
  service_provider: "Service provider",
} as const

/** Refresh every asset view after a change. */
export const refreshAssets = (cache: QueryClient) =>
  invalidate(cache, [
    allOf(assetsListAssetsQueryKey),
    allOf(assetsGetAssetQueryKey),
    allOf(assetsListEventsQueryKey),
    allOf(assetsListLocationsQueryKey),
    allOf(assetsListCompaniesQueryKey),
    allOf(assetsGetCompanyQueryKey),
    allOf(assetsListPeopleQueryKey),
    allOf(assetsListTypesQueryKey),
    allOf(assetsListModelsQueryKey),
    allOf(assetsGetFieldSetQueryKey),
    allOf(assetsListImagesQueryKey),
    allOf(assetsListDocumentsQueryKey),
    allOf(assetsListTargetDocumentsQueryKey),
    ["company-logo"],
    allOf(assetsListProductsQueryKey),
    allOf(assetsListLicensesQueryKey),
    allOf(assetsGetLicenseQueryKey),
    allOf(assetsListAssignmentsQueryKey),
    allOf(assetsListConsumablesQueryKey),
    allOf(assetsGetConsumableQueryKey),
    allOf(assetsListMovementsQueryKey),
    allOf(assetsConsumableCategoriesQueryKey),
    allOf(assetsListContractsQueryKey),
    allOf(assetsGetContractQueryKey),
    allOf(assetsListServicesQueryKey),
    allOf(assetsGetServiceQueryKey),
    allOf(assetsListRelationsQueryKey),
    allOf(assetsCmdbGraphQueryKey),
    allOf(assetsServiceCatalogQueryKey),
    allOf(assetsListLinksQueryKey),
    allOf(assetsLookupLinkQueryKey),
    allOf(assetsLinkCandidatesQueryKey),
    allOf(assetsSearchInventoryQueryKey),
    allOf(assetsSearchPaperlessQueryKey),
  ])

// Lookups for selects. People and companies are capped at the API maximum;
// a search-as-you-type select can replace this once lists grow larger.
const LOOKUP_LIMIT = 200

export function useAssetLookups() {
  const { can } = useAuth()
  const enabled = can("assets:read")
  const types = useQuery({ ...assetsListTypesOptions(), enabled })
  const locations = useQuery({ ...assetsListLocationsOptions(), enabled })
  const people = useQuery({
    ...assetsListPeopleOptions({ query: { limit: LOOKUP_LIMIT } }),
    enabled,
  })
  const companies = useQuery({
    ...assetsListCompaniesOptions({ query: { limit: LOOKUP_LIMIT } }),
    enabled,
  })
  return { types, locations, people, companies }
}

/** "Building / Room / Rack" for every location, keyed by id. */
export function locationPaths(locations: LocationPublic[]) {
  const byId = new Map(locations.map((item) => [item.id, item]))
  const paths = new Map<string, string>()
  const path = (item: LocationPublic, depth = 0): string => {
    const known = paths.get(item.id)
    if (known) return known
    const parent = item.parent_id ? byId.get(item.parent_id) : undefined
    const result =
      parent && depth < 64
        ? `${path(parent, depth + 1)} / ${item.name}`
        : item.name
    paths.set(item.id, result)
    return result
  }
  for (const item of locations) path(item)
  return paths
}

export function locationOptions(
  locations: LocationPublic[],
  empty = "No location",
): SearchableOption[] {
  const paths = locationPaths(locations)
  return [
    { value: "", label: empty },
    ...[...paths.entries()]
      .sort(([, a], [, b]) => a.localeCompare(b))
      .map(([value, label]) => ({ value, label })),
  ]
}

/** Mutation that toasts, refreshes all asset views and then calls `onDone`. */
export function useAssetMutation<T, R = unknown>(
  mutationFn: (value: T) => Promise<R>,
  /** Success toast; a function builds it from the result. */
  message: string | ((result: R) => string),
  onDone?: (result: R) => void,
) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  return useMutation({
    mutationFn,
    onSuccess: (result) => {
      showSuccessToast(typeof message === "string" ? message : message(result))
      void refreshAssets(cache)
      onDone?.(result)
    },
    onError: handleError.bind(showErrorToast),
  })
}

export type FieldSetEntity = FieldSetPublic["entity"]

export function useFieldSet(entity: FieldSetEntity) {
  const query = useQuery(assetsGetFieldSetOptions({ path: { entity } }))
  return query.data?.field_definitions ?? []
}
