import { useQuery } from "@tanstack/react-query"
import type { ComponentProps } from "react"
import { printersListGroupsOptions } from "@/client/@tanstack/react-query.gen"
import { NativeSelect } from "@/components/ui/native-select"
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

/** Group filter: "All groups" plus every group in use (value "" = all). */
export function GroupSelect({
  value,
  onChange,
  ...props
}: {
  value: string
  onChange: (group: string) => void
} & Omit<ComponentProps<typeof NativeSelect>, "value" | "onChange">) {
  const groups = usePrinterGroups()
  return (
    <NativeSelect
      value={value}
      onChange={(event) => onChange(event.target.value)}
      {...props}
    >
      <option value="">All groups</option>
      {groups.data?.map((group) => (
        <option key={group.name} value={group.name}>
          {group.name} ({group.active})
        </option>
      ))}
      {value && !groups.data?.some((group) => group.name === value) && (
        <option value={value}>{value}</option>
      )}
    </NativeSelect>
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
