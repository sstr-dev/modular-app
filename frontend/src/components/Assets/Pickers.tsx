import { useQuery } from "@tanstack/react-query"
import {
  assetsListAssetsOptions,
  assetsListServicesOptions,
} from "@/client/@tanstack/react-query.gen"
import {
  type SearchableOption,
  SearchableSelect,
} from "@/components/Common/SearchableSelect"
import { Label } from "@/components/ui/label"
import { useAssetLookups } from "./common"

/** Label plus searchable select, used by the asset dialogs. */
export function SelectField({
  id,
  label,
  value,
  onChange,
  options,
  disabled,
}: {
  id: string
  label: string
  value: string
  onChange: (value: string) => void
  options: SearchableOption[]
  disabled?: boolean
}) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <SearchableSelect
        id={id}
        value={value}
        onValueChange={onChange}
        options={options}
        disabled={disabled}
        searchPlaceholder={`Search ${label.toLowerCase()}…`}
      />
    </div>
  )
}

/**
 * Options for company, person, asset and service selects (`empty` is the ""
 * choice). Services load only when `withServices` is set.
 */
export function usePickerOptions({ withServices = false } = {}) {
  const { companies, people } = useAssetLookups()
  const assets = useQuery(
    assetsListAssetsOptions({ query: { limit: 200, sort: "name" } }),
  )
  const services = useQuery({
    ...assetsListServicesOptions({ query: { limit: 200 } }),
    enabled: withServices,
  })
  return {
    services: (empty: string): SearchableOption[] => [
      { value: "", label: empty },
      ...(services.data?.data ?? []).map((item) => ({
        value: item.id,
        label: item.name,
        description: [item.kind, item.environment].join(" · "),
      })),
    ],
    companies: (empty: string): SearchableOption[] => [
      { value: "", label: empty },
      ...(companies.data?.data ?? []).map((item) => ({
        value: item.id,
        label: item.name,
      })),
    ],
    people: (empty: string): SearchableOption[] => [
      { value: "", label: empty },
      ...(people.data?.data ?? []).map((item) => ({
        value: item.id,
        label: item.display_name,
        description: item.department ?? undefined,
      })),
    ],
    assets: (empty: string): SearchableOption[] => [
      { value: "", label: empty },
      ...(assets.data?.data ?? []).map((item) => ({
        value: item.id,
        label: item.name,
        description: [item.type_name, item.asset_tag]
          .filter(Boolean)
          .join(" · "),
      })),
    ],
  }
}
