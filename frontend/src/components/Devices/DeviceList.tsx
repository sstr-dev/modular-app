import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  CircleFadingArrowUp,
  Info,
  KeyRound,
  Pencil,
  Plus,
  Power,
  RefreshCw,
  RotateCw,
  Trash2,
} from "lucide-react"
import { useState } from "react"

import { type DevicePublic, DevicesService } from "@/client"
import { devicesListDevicesOptions } from "@/client/@tanstack/react-query.gen"
import {
  LinkTargetChip,
  useLinkTargets,
  useRecordAction,
} from "@/components/Assets/Links"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { formatTimestamp, handleError } from "@/utils"
import { DeviceDetails } from "./DeviceDetails"
import { supportsUpdates } from "./firmware"
import { PairDeviceDialog } from "./PairDeviceDialog"
import { PinDialog } from "./PinDialog"
import { deviceKeys } from "./queryKeys"
import { RenameDeviceDialog } from "./RenameDeviceDialog"
import { UpdateFirmwareDialog } from "./UpdateFirmwareDialog"

const PAGE_SIZE = 20

type Pending =
  | { kind: "rotate"; device: DevicePublic }
  | { kind: "delete"; device: DevicePublic }

function DeviceStatus({ device }: { device: DevicePublic }) {
  if (!device.enabled) return <Badge variant="outline">Disabled</Badge>
  if (!device.has_token)
    return <Badge variant="warning">Waiting for device</Badge>
  return (
    <div className="flex flex-wrap gap-1">
      <Badge variant={device.online ? "success" : "outline"}>
        {device.online ? "Online" : "Offline"}
      </Badge>
      {device.rotation_requested_at && (
        <Badge variant="warning">New token pending</Badge>
      )}
      {device.update?.state === "sent" && (
        <Badge variant="info">Updating to {device.update.version}</Badge>
      )}
      {device.update?.state === "failed" && (
        <Badge
          variant="danger"
          title={device.update.error ?? undefined}
          className="max-w-full whitespace-normal"
        >
          Update failed{device.update.error ? `: ${device.update.error}` : ""}
        </Badge>
      )}
    </div>
  )
}

/** Paired devices with their actions (pairing, PIN, token, firmware update). */
export function DeviceList() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const [pairOpen, setPairOpen] = useState(false)
  const [renaming, setRenaming] = useState<DevicePublic | null>(null)
  const [pinFor, setPinFor] = useState<DevicePublic | null>(null)
  const [updating, setUpdating] = useState<DevicePublic | null>(null)
  // By id, so the open panel follows the list's refreshes.
  const [selected, setSelected] = useState<string | null>(null)
  const [pending, setPending] = useState<Pending | null>(null)
  const refresh = () => invalidate(queryClient, deviceKeys)
  const listing = useQuery({
    ...devicesListDevicesOptions({
      query: { skip: page * PAGE_SIZE, limit: PAGE_SIZE },
    }),
    enabled: !!user?.is_superuser,
    refetchInterval: 10000,
  })
  const selectedDevice = listing.data?.find((device) => device.id === selected)
  const toggle = useMutation({
    mutationFn: async (device: DevicePublic) =>
      DevicesService.updateDevice({
        path: { device_id: device.id },
        body: { enabled: !device.enabled },
      }),
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const confirm = useMutation({
    mutationFn: async ({ kind, device }: Pending) =>
      kind === "rotate"
        ? DevicesService.rotateDeviceToken({ path: { device_id: device.id } })
        : DevicesService.deleteDevice({ path: { device_id: device.id } }),
    onSuccess: (_data, { kind, device }) => {
      showSuccessToast(
        kind === "rotate"
          ? `${device.name} gets a new token with its next heartbeat`
          : `${device.name} deleted`,
      )
      setPending(null)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: refresh,
  })
  const assetLinks = useLinkTargets("device")
  const recordAsset = useRecordAction("device")
  const columns: DataTableColumn<DevicePublic>[] = [
    {
      accessorKey: "name",
      header: "Device",
      cell: ({ row }) => (
        <div>
          <p className="font-medium">{row.original.name}</p>
          <p className="text-xs text-muted-foreground">
            {row.original.kind}
            {row.original.firmware ? ` · ${row.original.firmware}` : ""}
          </p>
          <LinkTargetChip target={assetLinks.get(row.original.id)} />
        </div>
      ),
    },
    {
      id: "status",
      header: "Status",
      cell: ({ row }) => <DeviceStatus device={row.original} />,
    },
    {
      id: "network",
      header: "Network",
      cell: ({ row }) => {
        const rssi = row.original.status.rssi
        return (
          <div className="text-sm">
            <p className="font-mono">{row.original.last_ip ?? "—"}</p>
            {typeof rssi === "number" && (
              <p className="text-xs text-muted-foreground">{rssi} dBm</p>
            )}
          </div>
        )
      },
    },
    {
      accessorKey: "last_seen_at",
      header: "Last contact",
      cell: ({ row }) => formatTimestamp(row.original.last_seen_at, "Never"),
    },
    {
      id: "actions",
      header: "",
      cell: ({ row }) => {
        const device = row.original
        return (
          <RowActionsMenu
            label={`Actions for ${device.name}`}
            actions={[
              {
                label: "Details",
                icon: <Info />,
                onSelect: () => setSelected(device.id),
              },
              recordAsset.action(
                device.id,
                device.name,
                assetLinks.get(device.id),
              ),
              {
                label: "Rename",
                icon: <Pencil />,
                onSelect: () => setRenaming(device),
              },
              {
                label: "Set PIN",
                icon: <KeyRound />,
                hidden: !device.has_token,
                disabled: !device.online,
                onSelect: () => setPinFor(device),
              },
              {
                label: "Update firmware",
                icon: <CircleFadingArrowUp />,
                hidden: !device.has_token || !supportsUpdates(device),
                disabled: !device.online || device.update?.state === "sent",
                onSelect: () => setUpdating(device),
              },
              {
                label: device.enabled ? "Disable" : "Enable",
                icon: <Power />,
                disabled: toggle.isPending,
                onSelect: () => toggle.mutate(device),
              },
              {
                label: "Rotate token",
                icon: <RotateCw />,
                hidden: !device.has_token,
                onSelect: () => setPending({ kind: "rotate", device }),
              },
              {
                label: "Delete",
                icon: <Trash2 />,
                destructive: true,
                onSelect: () => setPending({ kind: "delete", device }),
              },
            ]}
          />
        )
      },
    },
  ]
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="outline" onClick={() => void refresh()}>
          <RefreshCw />
          Refresh
        </Button>
        <Button onClick={() => setPairOpen(true)}>
          <Plus />
          Pair device
        </Button>
      </div>
      <QueryState
        pending={listing.isPending}
        error={listing.isError}
        loadingMessage="Loading devices…"
        skeleton="table"
        errorMessage="Unable to load devices."
        onRetry={() => void listing.refetch()}
      />
      {listing.data && (
        <DataTable
          columns={columns}
          data={listing.data}
          manualPagination
          emptyMessage="No devices yet. Start a device without token and enter the code from its display."
        />
      )}
      <Pager
        page={page}
        onPageChange={setPage}
        hasNext={!!listing.data && listing.data.length === PAGE_SIZE}
        busy={listing.isFetching}
      />
      {pairOpen && <PairDeviceDialog onClose={() => setPairOpen(false)} />}
      {recordAsset.dialog}
      {selectedDevice && (
        <DeviceDetails
          device={selectedDevice}
          onClose={() => setSelected(null)}
        />
      )}
      {pinFor && <PinDialog device={pinFor} onClose={() => setPinFor(null)} />}
      {updating && (
        <UpdateFirmwareDialog
          device={updating}
          onClose={() => setUpdating(null)}
        />
      )}
      {renaming && (
        <RenameDeviceDialog
          device={renaming}
          onClose={() => setRenaming(null)}
        />
      )}
      <ConfirmDialog
        open={!!pending}
        onOpenChange={(open) => {
          if (!open) setPending(null)
        }}
        title={pending?.kind === "rotate" ? "Rotate token" : "Delete device"}
        description={
          pending?.kind === "rotate"
            ? `${pending.device.name} gets a new token with its next heartbeat. The current token stays valid until the device uses the new one.`
            : `Delete ${pending?.device.name}? Its token stops working and the device has to pair again.`
        }
        confirmLabel={pending?.kind === "rotate" ? "Rotate token" : "Delete"}
        destructive={pending?.kind === "delete"}
        pending={confirm.isPending}
        onConfirm={() => {
          if (pending) confirm.mutate(pending)
        }}
      />
    </div>
  )
}
