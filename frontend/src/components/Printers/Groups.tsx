import { useQuery } from "@tanstack/react-query"
import { printersListGroupsOptions } from "@/client/@tanstack/react-query.gen"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import useAuth from "@/hooks/useAuth"

/** Printer groups in use; cached briefly, shared by filters and forms. */
export function usePrinterGroups() {
  const { can } = useAuth()
  return useQuery({
    ...printersListGroupsOptions(),
    enabled: can("printers:read"),
    staleTime: 30_000,
  })
}

/** Searchable group filter: "All groups" plus every group in use (value "" = all). */
export function GroupSelect({
  id,
  value,
  onChange,
}: {
  id?: string
  value: string
  onChange: (group: string) => void
}) {
  const groups = usePrinterGroups()
  const options = [
    { value: "", label: "All groups" },
    ...(groups.data ?? []).map((group) => ({
      value: group.name,
      label: group.name,
      description: `${group.active} active / ${group.printers} printers`,
    })),
  ]
  if (value && !options.some((option) => option.value === value))
    options.push({ value, label: value, description: "Not in use" })
  return (
    <SearchableSelect
      id={id}
      value={value}
      onValueChange={onChange}
      options={options}
      searchPlaceholder="Search groups…"
      emptyMessage="No matching group."
    />
  )
}

/** Suggestions for free-text group inputs; pair with `list={GROUPS_LIST_ID}`. */
export const GROUPS_LIST_ID = "printer-group-suggestions"
export function GroupSuggestions() {
  const groups = usePrinterGroups()
  return (
    <datalist id={GROUPS_LIST_ID}>
      {groups.data?.map((group) => (
        <option key={group.name} value={group.name} />
      ))}
    </datalist>
  )
}
