import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Trash2 } from "lucide-react"
import { useState } from "react"
import { JobsService, type RulePublic } from "@/client"
import { jobsListRulesOptions } from "@/client/@tanstack/react-query.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Button } from "@/components/ui/button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"
import { jobKeys } from "./queryKeys"

const PAGE_SIZE = 50

/** Event-triggered rules with delete; creating and editing open the parent's editor. */
export function EventRules({
  canCreate,
  onEdit,
}: {
  canCreate: boolean
  /** No rule means a new one. */
  onEdit: (rule?: RulePublic) => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const [deleting, setDeleting] = useState<RulePublic | null>(null)
  const rules = useQuery(
    jobsListRulesOptions({
      query: { skip: page * PAGE_SIZE, limit: PAGE_SIZE },
    }),
  )
  const remove = useMutation({
    mutationFn: (id: string) =>
      JobsService.deleteRule({ path: { rule_id: id } }),
    onSuccess: async () => {
      setDeleting(null)
      setPage(0)
      showSuccessToast("Rule deleted")
      await invalidate(cache, jobKeys)
    },
    onError: handleError.bind(showErrorToast),
  })
  const columns: DataTableColumn<RulePublic>[] = [
    { accessorKey: "name", header: "Name" },
    { accessorKey: "event", header: "Event" },
    { accessorKey: "handler", header: "Handler" },
    {
      accessorKey: "enabled",
      header: "Status",
      cell: ({ row }) => (
        <StatusBadge status={row.original.enabled ? "enabled" : "disabled"} />
      ),
    },
    {
      id: "actions",
      header: () => <span className="sr-only">Actions</span>,
      cell: ({ row }) => (
        <div className="flex justify-end">
          <RowActionsMenu
            label={`Actions for rule ${row.original.name}`}
            actions={[
              {
                label: "Edit",
                icon: <Pencil />,
                onSelect: () => onEdit(row.original),
              },
              {
                label: "Delete",
                icon: <Trash2 />,
                destructive: true,
                onSelect: () => setDeleting(row.original),
              },
            ]}
          />
        </div>
      ),
    },
  ]
  return (
    <>
      <Button disabled={!canCreate} onClick={() => onEdit()}>
        New event rule
      </Button>
      <QueryState
        pending={rules.isPending}
        error={rules.isError}
        loadingMessage="Loading rules…"
        skeleton="table"
        errorMessage="Unable to load event rules."
        onRetry={() => void rules.refetch()}
      />
      {rules.data && (
        <div className="overflow-x-auto">
          <DataTable
            columns={columns}
            data={rules.data}
            manualPagination
            emptyMessage="No event rules yet."
          />
        </div>
      )}
      <Pager
        label="Rule pages"
        page={page}
        onPageChange={setPage}
        hasNext={rules.data?.length === PAGE_SIZE}
        busy={rules.isFetching || rules.isError}
      />
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => {
          if (!open) setDeleting(null)
        }}
        title="Delete event rule"
        description={`Delete “${deleting?.name}”? Existing jobs will remain available.`}
        confirmLabel="Delete rule"
        destructive
        pending={remove.isPending}
        onConfirm={() => {
          if (deleting) remove.mutate(deleting.id)
        }}
      />
    </>
  )
}
