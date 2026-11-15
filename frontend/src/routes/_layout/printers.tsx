import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Pencil, Plus, RefreshCw, Trash2 } from "lucide-react"
import { useState } from "react"

import { type PrinterPublic, PrintersService, UsersService } from "@/client"
import {
  printersListPrintersOptions,
  printersListPrintersQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { CsvExportButton } from "@/components/Common/CsvExportButton"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { PageHeader } from "@/components/Common/PageHeader"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { PrinterCosts } from "@/components/Printers/Costs/PrinterCosts"
import { GroupSelect } from "@/components/Printers/Groups"
import { PrinterBackup } from "@/components/Printers/PrinterBackup"
import { PrinterEditor } from "@/components/Printers/PrinterEditor"
import { PrinterImport } from "@/components/Printers/PrinterImport"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

type Printer = PrinterPublic

export const Route = createFileRoute("/_layout/printers")({
  staticData: { breadcrumb: "Printers" },
  component: Printers,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Printers" }],
  }),
})

function Printers() {
  const { user } = useAuth()
  const cache = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const [group, setGroup] = useState("")
  const [editor, setEditor] = useState<Printer | "new" | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Printer | null>(null)
  const refresh = () =>
    cache.invalidateQueries({ queryKey: printersListPrintersQueryKey() })
  const listing = useQuery({
    ...printersListPrintersOptions({
      query: { skip: page * 20, limit: 20, ...(group ? { group } : {}) },
    }),
    enabled: !!user?.is_superuser,
  })
  const remove = useMutation({
    mutationFn: (id: string) =>
      PrintersService.deletePrinter({ path: { printer_id: id } }),
    onSuccess: () => {
      setDeleteTarget(null)
      if (listing.data?.data.length === 1 && page > 0) setPage(page - 1)
      showSuccessToast("Printer deleted")
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const columns: DataTableColumn<Printer>[] = [
    { accessorKey: "name", header: "Printer" },
    { accessorKey: "provider", header: "Provider" },
    { accessorKey: "provider_variant", header: "Variant" },
    { accessorKey: "model", header: "Model" },
    { accessorKey: "group", header: "Group" },
    {
      id: "status",
      header: "Status",
      cell: ({ row }) =>
        !row.original.is_active ? (
          <span title={row.original.decommission_note ?? undefined}>
            <StatusBadge status="Decommissioned" variant="secondary" />
          </span>
        ) : row.original.is_held ? (
          <StatusBadge status="Held" variant="warning" />
        ) : (
          <StatusBadge status="Active" variant="success" />
        ),
    },
    { accessorKey: "version", header: "Version" },
    {
      id: "actions",
      header: () => <span className="sr-only">Actions</span>,
      cell: ({ row }) => (
        <div className="flex justify-end">
          <RowActionsMenu
            label={`Actions for ${row.original.name}`}
            actions={[
              {
                label: "Details / Edit",
                icon: <Pencil />,
                onSelect: () => setEditor(row.original),
              },
              {
                label: "Delete",
                icon: <Trash2 />,
                destructive: true,
                onSelect: () => setDeleteTarget(row.original),
              },
            ]}
          />
        </div>
      ),
    },
  ]
  if (!user?.is_superuser) return null
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Printers"
        description="Manage printer details and connection settings."
        actions={
          <div className="flex flex-wrap gap-2">
            <PrinterImport onImported={() => void refresh()} />
            <PrinterBackup onRestored={() => void refresh()} />
            <PrinterCosts />
            <CsvExportButton
              name="printers"
              fetch={async () =>
                (await PrintersService.exportPrinters({ responseType: "blob" }))
                  .data
              }
            />
            <Button variant="outline" onClick={() => void refresh()}>
              <RefreshCw />
              Refresh
            </Button>
            <Button onClick={() => setEditor("new")}>
              <Plus />
              New printer
            </Button>
          </div>
        }
      />
      <div className="max-w-sm space-y-2">
        <Label htmlFor="printer-group-filter">Filter by group</Label>
        <GroupSelect
          id="printer-group-filter"
          value={group}
          onChange={(next) => {
            setGroup(next)
            setPage(0)
          }}
        />
      </div>
      <QueryState
        pending={listing.isPending}
        error={listing.isError}
        loadingMessage="Loading printers…"
        skeleton="table"
        errorMessage="Unable to load printers."
        onRetry={() => void listing.refetch()}
      />
      {listing.data && (
        <>
          <DataTable
            columns={columns}
            data={listing.data.data}
            manualPagination
            emptyMessage="No printers found."
          />
          <Pager
            page={page}
            onPageChange={setPage}
            count={listing.data.count}
            pageSize={20}
            noun="printers"
            busy={listing.isFetching}
          />
        </>
      )}
      {editor !== null && (
        <PrinterEditor
          key={editor === "new" ? "new" : `${editor.id}:${editor.version}`}
          printer={editor === "new" ? undefined : editor}
          onClose={() => setEditor(null)}
          onSaved={() => {
            setEditor(null)
            void refresh()
          }}
          onReload={(printer) => {
            setEditor(printer)
            void refresh()
          }}
        />
      )}
      <ConfirmDialog
        open={!!deleteTarget}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
        title="Delete printer?"
        description={`Permanently delete “${deleteTarget?.name ?? ""}”?`}
        confirmLabel="Delete printer"
        destructive
        pending={remove.isPending}
        onConfirm={() => {
          if (deleteTarget) remove.mutate(deleteTarget.id)
        }}
      />
    </div>
  )
}
