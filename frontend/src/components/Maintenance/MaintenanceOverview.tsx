import { useQuery } from "@tanstack/react-query"
import { Wrench } from "lucide-react"
import { maintenanceListMaintenanceOverviewOptions } from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryState } from "@/components/Common/QueryState"
import { SubjectTaskList } from "@/components/Maintenance/shared"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"

export const STATUS_FILTERS = {
  attention: { label: "Due and due soon", status: ["due", "soon"] },
  due: { label: "Due", status: ["due"] },
  all: { label: "All tasks", status: ["due", "soon", "ok"] },
} as const
export type StatusFilter = keyof typeof STATUS_FILTERS
export const KIND_FILTERS = {
  all: "Printers and assets",
  printer: "Printers",
  asset: "Assets",
} as const
export type KindFilter = keyof typeof KIND_FILTERS

const REFRESH_SECONDS = 60

/**
 * Maintenance tasks of all printers and assets the user may read, most
 * urgent first; marking done works here as on the object's tab.
 */
export function MaintenanceOverview({
  status,
  kind,
  onChange,
}: {
  status: StatusFilter
  kind: KindFilter
  onChange: (filters: { status: StatusFilter; kind: KindFilter }) => void
}) {
  const tasks = useQuery({
    ...maintenanceListMaintenanceOverviewOptions({
      query: {
        status: [...STATUS_FILTERS[status].status],
        kind: kind === "all" ? undefined : [kind],
      },
    }),
    refetchInterval: REFRESH_SECONDS * 1000,
  })
  return (
    <section className="space-y-4" aria-label="Maintenance tasks">
      <div className="flex flex-wrap gap-4">
        <div className="space-y-2">
          <Label htmlFor="maintenance-status">Status</Label>
          <NativeSelect
            id="maintenance-status"
            value={status}
            onChange={(event) =>
              onChange({ kind, status: event.target.value as StatusFilter })
            }
          >
            {Object.entries(STATUS_FILTERS).map(([value, { label }]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-2">
          <Label htmlFor="maintenance-kind">Show</Label>
          <NativeSelect
            id="maintenance-kind"
            value={kind}
            onChange={(event) =>
              onChange({ status, kind: event.target.value as KindFilter })
            }
          >
            {Object.entries(KIND_FILTERS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
      </div>
      <QueryState
        pending={tasks.isPending}
        error={tasks.isError}
        loadingMessage="Loading maintenance…"
        skeleton="table"
        errorMessage="Unable to load maintenance tasks."
        onRetry={() => void tasks.refetch()}
      />
      {tasks.data?.length === 0 && (
        <EmptyState
          compact
          icon={Wrench}
          title={
            status === "all"
              ? "No maintenance tasks."
              : "Nothing due right now."
          }
          description="Tasks are added on the Maintenance tab of a printer or an asset."
        />
      )}
      {!!tasks.data?.length && <SubjectTaskList items={tasks.data} />}
    </section>
  )
}
