import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { FileUp, PackageOpen, Trash2 } from "lucide-react"
import { useState } from "react"
import { type DeviceFirmwarePublic, DevicesService } from "@/client"
import { devicesListFirmwareOptions } from "@/client/@tanstack/react-query.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { Button } from "@/components/ui/button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { formatBytes } from "@/lib/utils"
import { formatTimestamp, handleError } from "@/utils"
import { firmwareKeys } from "./queryKeys"
import { RegistryFirmwareDialog } from "./RegistryFirmwareDialog"
import { UploadFirmwareDialog } from "./UploadFirmwareDialog"

/** Firmware images for over-the-air updates ("Update firmware" per device). */
export function FirmwareFiles() {
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [uploading, setUploading] = useState(false)
  const [fromRegistry, setFromRegistry] = useState(false)
  const [deleting, setDeleting] = useState<DeviceFirmwarePublic | null>(null)
  const listing = useQuery(devicesListFirmwareOptions())
  const remove = useMutation({
    mutationFn: async (item: DeviceFirmwarePublic) =>
      DevicesService.deleteFirmware({ path: { firmware_id: item.id } }),
    onSuccess: (_data, item) => {
      showSuccessToast(`${item.version} deleted`)
      setDeleting(null)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => invalidate(queryClient, firmwareKeys),
  })
  const columns: DataTableColumn<DeviceFirmwarePublic>[] = [
    {
      accessorKey: "version",
      header: "Version",
      cell: ({ row }) => (
        <div>
          <p className="font-medium">{row.original.version}</p>
          <p className="text-xs text-muted-foreground break-all">
            {row.original.filename}
            {row.original.notes ? ` · ${row.original.notes}` : ""}
          </p>
        </div>
      ),
    },
    {
      id: "target",
      header: "Target",
      cell: ({ row }) => (
        <div className="text-sm">
          <p className="font-mono">{row.original.chip}</p>
          {row.original.board && (
            <p className="text-xs text-muted-foreground">
              {row.original.board}
            </p>
          )}
        </div>
      ),
    },
    {
      accessorKey: "size",
      header: "Size",
      cell: ({ row }) => formatBytes(row.original.size),
    },
    {
      accessorKey: "created_at",
      header: "Uploaded",
      cell: ({ row }) => formatTimestamp(row.original.created_at),
    },
    {
      id: "actions",
      header: "",
      cell: ({ row }) => (
        <RowActionsMenu
          label={`Actions for ${row.original.version}`}
          actions={[
            {
              label: "Delete",
              icon: <Trash2 />,
              destructive: true,
              onSelect: () => setDeleting(row.original),
            },
          ]}
        />
      ),
    },
  ]
  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold">Firmware files</h2>
          <p className="text-sm text-muted-foreground">
            Images for over-the-air updates. Install one with "Update firmware"
            in a device's actions. Images that CI publishes come in with “From
            registry”; from the firmware project,{" "}
            <code>pio run -e esp32s3 -t upload_server</code> builds and uploads
            in one step.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setFromRegistry(true)}>
            <PackageOpen />
            From registry
          </Button>
          <Button variant="outline" onClick={() => setUploading(true)}>
            <FileUp />
            Upload firmware
          </Button>
        </div>
      </div>
      <QueryState
        pending={listing.isPending}
        error={listing.isError}
        loadingMessage="Loading firmware files…"
        skeleton="table"
        errorMessage="Unable to load firmware files."
        onRetry={() => void listing.refetch()}
      />
      {listing.data && (
        <DataTable
          columns={columns}
          data={listing.data}
          emptyMessage="No firmware files yet."
        />
      )}
      {fromRegistry && (
        <RegistryFirmwareDialog onClose={() => setFromRegistry(false)} />
      )}
      {uploading && (
        <UploadFirmwareDialog onClose={() => setUploading(false)} />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => {
          if (!open) setDeleting(null)
        }}
        title="Delete firmware"
        description={`Delete ${deleting?.version} (${deleting?.filename})? A running update with it fails.`}
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        onConfirm={() => {
          if (deleting) remove.mutate(deleting)
        }}
      />
    </section>
  )
}
