import type { DevicePublic } from "@/client"
import { DetailPanel } from "@/components/Common/DetailPanel"
import { formatBytes } from "@/lib/utils"
import { formatTimestamp } from "@/utils"

/** Known inventory keys in display order; unknown keys follow alphabetically. */
const LABELS: Record<string, string> = {
  firmware: "Firmware",
  build: "Built",
  board: "Board",
  chip: "Chip",
  chip_revision: "Chip revision",
  cores: "CPU cores",
  cpu_mhz: "CPU clock (MHz)",
  flash_bytes: "Flash",
  psram_bytes: "PSRAM",
  heap_bytes: "RAM (heap)",
  mac: "MAC address",
  arduino_core: "Arduino core",
  esp_idf: "ESP-IDF",
  reset_reason: "Last reset",
  nfc_reader: "NFC reader",
  display: "Display",
  scale: "Scale",
  scale_calibrated: "Scale calibrated",
}

const STATUS_LABELS: Record<string, string> = {
  rssi: "Wi-Fi signal",
  uptime_s: "Uptime",
  free_heap: "Free RAM",
}

function formatDuration(seconds: number) {
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  if (days) return `${days} d ${hours} h`
  if (hours) return `${hours} h ${minutes} min`
  return `${minutes} min`
}

function formatValue(name: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—"
  if (typeof value === "boolean") return value ? "Yes" : "No"
  if (typeof value === "number") {
    if (name.endsWith("_bytes") || name === "free_heap")
      return value ? formatBytes(value) : "None"
    if (name === "rssi") return `${value} dBm`
    if (name === "uptime_s") return formatDuration(value)
  }
  return String(value)
}

function label(name: string, labels: Record<string, string>) {
  return labels[name] ?? name.replaceAll("_", " ")
}

function FieldList({
  values,
  labels,
}: {
  values: Record<string, unknown>
  labels: Record<string, string>
}) {
  const order = Object.keys(labels)
  const names = Object.keys(values).sort((a, b) => {
    const ia = order.indexOf(a)
    const ib = order.indexOf(b)
    return (ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib) || a.localeCompare(b)
  })
  return (
    <dl className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-[auto_1fr]">
      {names.map((name) => (
        <div key={name} className="contents">
          <dt className="text-muted-foreground">{label(name, labels)}</dt>
          <dd className="break-all">{formatValue(name, values[name])}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Connection state and the hardware/software inventory a device reported. */
export function DeviceDetails({
  device,
  onClose,
}: {
  device: DevicePublic
  onClose: () => void
}) {
  const connection: Record<string, unknown> = {
    last_contact: formatTimestamp(device.last_seen_at, "Never"),
    ip_address: device.last_ip,
    ...device.status,
  }
  const hasInventory = Object.keys(device.inventory).length > 0
  return (
    <DetailPanel
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title={device.name}
      description={`${device.kind}${device.firmware ? ` · ${device.firmware}` : ""}`}
    >
      <section className="space-y-2">
        <h3 className="font-medium">Connection</h3>
        <FieldList
          values={connection}
          labels={{
            last_contact: "Last contact",
            ip_address: "IP address",
            ...STATUS_LABELS,
          }}
        />
      </section>
      <section className="space-y-2">
        <h3 className="font-medium">Hardware and software</h3>
        {hasInventory ? (
          <>
            <FieldList values={device.inventory} labels={LABELS} />
            <p className="text-xs text-muted-foreground">
              Reported {formatTimestamp(device.inventory_at)}
            </p>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">
            Not reported yet. The device sends it after its next start.
          </p>
        )}
      </section>
    </DetailPanel>
  )
}
