import { useMutation, useQueryClient } from "@tanstack/react-query"
import { FileUp, Upload } from "lucide-react"
import { useState } from "react"
import { AssetsService, type StructuredImportResult } from "@/client"
import { Disclosure } from "@/components/Common/Disclosure"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { refreshAssets } from "./common"
import { EditDialog } from "./EditDialog"
import { ExportMenu } from "./ExportMenu"

export type ImportRequest<F extends string> = {
  text: string | null
  file: File | null
  format: F
  dry_run: boolean
}

/**
 * Paste text or choose a file, check (dry run) and import. Used for asset
 * types (YAML/JSON) and for locations, companies and people.
 */
export function StructuredImportDialog<F extends string>({
  title,
  description,
  formats,
  example,
  accept,
  run,
  onClose,
}: {
  title: string
  description: string
  formats: { value: F; label: string }[]
  /** Example text per format for "Insert example". */
  example?: Partial<Record<F, string>>
  accept: string
  run: (request: ImportRequest<F>) => Promise<StructuredImportResult>
  onClose: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [format, setFormat] = useState<F>(formats[0].value)
  const [text, setText] = useState("")
  const [file, setFile] = useState<File | null>(null)
  const [result, setResult] = useState<StructuredImportResult | null>(null)
  const mutation = useMutation({
    mutationFn: (dryRun: boolean) =>
      run({
        text: file ? null : text,
        file,
        format,
        dry_run: dryRun,
      }),
    onSuccess: (data) => {
      setResult(data)
      if (!data.dry_run) {
        void refreshAssets(cache)
        showSuccessToast(
          `Imported: ${data.created} created, ${data.updated} updated`,
        )
      }
    },
    onError: handleError.bind(showErrorToast),
  })
  const ready = Boolean(file || text.trim())
  const reset = () => setResult(null)
  return (
    <EditDialog
      wide
      title={title}
      description={description}
      pending={mutation.isPending}
      submitLabel="Import"
      onSubmit={() => ready && mutation.mutate(false)}
      onClose={onClose}
    >
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-2">
          <Label htmlFor="structured-format">Format</Label>
          <NativeSelect
            id="structured-format"
            value={format}
            disabled={Boolean(file)}
            onChange={(event) => {
              setFormat(event.target.value as F)
              reset()
            }}
          >
            {formats.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-2">
          <Label htmlFor="structured-file">or file</Label>
          <Input
            id="structured-file"
            type="file"
            accept={accept}
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null)
              reset()
            }}
          />
        </div>
        {example?.[format] && !file && (
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setText(example[format] ?? "")
              reset()
            }}
          >
            Insert example
          </Button>
        )}
      </div>
      {!file && (
        <div className="space-y-2">
          <Label htmlFor="structured-text">Text</Label>
          <Textarea
            id="structured-text"
            className="max-h-[45vh] min-h-64 overflow-y-auto font-mono text-xs [field-sizing:fixed]"
            spellCheck={false}
            value={text}
            onChange={(event) => {
              setText(event.target.value)
              reset()
            }}
          />
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          disabled={!ready || mutation.isPending}
          onClick={() => mutation.mutate(true)}
        >
          <FileUp /> Check
        </Button>
        <span className="text-sm text-muted-foreground">
          Checks without saving; Import saves.
        </span>
      </div>
      {result && <ImportReport result={result} />}
    </EditDialog>
  )
}

export function ImportReport({ result }: { result: StructuredImportResult }) {
  return (
    <section aria-label="Import result" className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">
          {result.dry_run ? "Check (nothing saved):" : "Imported:"}
        </span>
        <Badge variant="success">{result.created} new</Badge>
        <Badge variant="info">{result.updated} changed</Badge>
        <Badge variant="secondary">{result.unchanged} unchanged</Badge>
        {result.error_count > 0 && (
          <Badge variant="danger">{result.error_count} errors</Badge>
        )}
      </div>
      {result.errors.length > 0 && (
        <ul className="space-y-1 rounded-md border border-destructive/40 p-2">
          {result.errors.map((error, index) => (
            <li key={index}>
              <span className="font-medium">{error.item}:</span> {error.message}
            </li>
          ))}
        </ul>
      )}
      {result.items.length > 0 && (
        <Disclosure summary={`Details (${result.items.length})`}>
          <ul className="max-h-60 space-y-0.5 overflow-y-auto">
            {result.items.map((item, index) => (
              <li key={index} className="flex gap-2">
                <span className="w-20 shrink-0 text-muted-foreground">
                  {item.action}
                </span>
                <span className="w-20 shrink-0 text-muted-foreground">
                  {item.kind}
                </span>
                <span className="min-w-0 break-words">{item.name}</span>
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
    </section>
  )
}

/** Suggested asset types (Assets → Types & models → Import → Insert example). */
export const EXAMPLE_TYPES = `types:
  - key: printer_3d
    name: 3D printer
    category: peripheral
    fields:
      - {key: build_volume, label: Build volume, type: text, help: "e.g. 220×220×250 mm"}
      - {key: nozzle_mm, label: Nozzle, type: number, unit: mm, default: 0.4}
      - {key: tools, label: Tools, type: number, default: 1}
      - {key: kinematics, label: Kinematics, type: select, options: [CoreXY, Bedslinger, Delta]}
      - {key: enclosed, label: Enclosed, type: bool}
  - key: spool_station
    name: Spool station
    category: iot
    fields:
      - {key: reader, label: NFC reader, type: select, options: [PN532, PN5180]}
      - {key: scale, label: Scale, type: bool}
      - {key: board, label: Board, type: text}
  - key: server
    name: Server
    category: computer
    fields:
      - {key: cpu, label: CPU, type: text, group: Hardware}
      - {key: ram_gb, label: RAM, type: number, unit: GB, group: Hardware}
      - {key: storage, label: Storage, type: text, group: Hardware}
      - {key: os, label: OS / hypervisor, type: select, options: [Proxmox, Unraid, Debian, Ubuntu, Windows, Other], group: Management}
      - {key: oob_url, label: Out-of-band access, type: url, group: Management}
  - key: root_server
    name: Root server (rented)
    category: computer
    fields:
      - {key: product, label: Provider product, type: text}
      - {key: datacenter, label: Data center, type: text}
      - {key: provider_id, label: Server number at provider, type: text}
      - {key: cpu, label: CPU, type: text}
      - {key: ram_gb, label: RAM, type: number, unit: GB}
  - key: virtual_machine
    name: Virtual machine
    category: virtual
    fields:
      - {key: vcpu, label: vCPU, type: number}
      - {key: ram_gb, label: RAM, type: number, unit: GB}
      - {key: disk_gb, label: Disk, type: number, unit: GB}
      - {key: vm_id, label: Hypervisor ID, type: text}
  - key: workstation
    name: Workstation / laptop
    category: computer
    fields:
      - {key: cpu, label: CPU, type: text}
      - {key: ram_gb, label: RAM, type: number, unit: GB}
      - {key: os, label: OS, type: text}
  - key: sbc
    name: Single-board computer
    category: computer
    fields:
      - {key: board, label: Board, type: select, options: [Raspberry Pi 4, Raspberry Pi 5, Other]}
      - {key: boot_media, label: Boot media, type: select, options: [SD card, NVMe, USB]}
  - key: network_device
    name: Network device
    category: network
    fields:
      - {key: role, label: Role, type: select, options: [Router, Switch, Firewall, Access point]}
      - {key: ports, label: Ports, type: number}
      - {key: poe, label: PoE, type: bool}
      - {key: management_url, label: Management, type: url}
  - key: iot_device
    name: IoT device
    category: iot
    fields:
      - {key: protocol, label: Protocol, type: select, options: [Zigbee, Matter, Thread, Wi-Fi, Z-Wave, Bluetooth]}
      - {key: device_id, label: IEEE / device ID, type: text}
      - {key: battery, label: Battery powered, type: bool}
      - {key: battery_type, label: Battery type, type: text}
      - {key: ha_area, label: Home Assistant area, type: text}
  - key: monitor
    name: Monitor
    category: peripheral
    fields:
      - {key: size_in, label: Size, type: number, unit: in}
      - {key: resolution, label: Resolution, type: text}
      - {key: inputs, label: Inputs, type: multiselect, options: [HDMI, DisplayPort, USB-C, VGA, DVI]}
  - key: peripheral
    name: Peripheral
    category: peripheral
  - key: ups
    name: UPS / power
    category: other
    fields:
      - {key: power_va, label: Power, type: number, unit: VA}
      - {key: battery_due, label: Battery replacement due, type: date}
  - key: rack
    name: Rack
    category: enclosure
    fields:
      - {key: units, label: Height units, type: number, unit: U}
      - {key: width, label: Width, type: select, options: [10 inch, 19 inch]}
      - {key: depth_mm, label: Depth, type: number, unit: mm}
  - key: case
    name: Case
    category: enclosure
    fields:
      - {key: form_factor, label: Form factor, type: select, options: [Rack-mount, Tower, Desktop, Small form factor, Mini PC]}
      - {key: rack_units, label: Rack units, type: number, unit: U, help: Rack-mount only}
      - {key: rack_position, label: Rack position, type: number, unit: U, help: "Lowest unit used, rack-mount only"}
      - {key: board_sizes, label: Mainboard sizes, type: multiselect, options: [E-ATX, ATX, Micro-ATX, Mini-ITX]}
      - {key: drive_bays, label: Drive bays, type: text, help: 'e.g. 8 × 3.5", 2 × 2.5"'}
      - {key: psu, label: Power supply, type: text}
`

export const EXAMPLE_MASTER: Record<
  "locations" | "companies" | "people",
  { csv: string; yaml: string }
> = {
  locations: {
    csv: "Path;Kind;Description\nHome;Site;\nHome / Office;Room;\nHome / Office / Rack 1;Rack;19 inch, 12 U\n",
    yaml: "- {path: Home, kind: site}\n- {path: Home / Office, kind: room}\n- {path: Home / Office / Rack 1, kind: rack, description: '19 inch, 12 U'}\n",
  },
  companies: {
    csv: "Name;Roles;Website;Support email\nExample Hosting;Service provider, Supplier;https://example.com;support@example.com\n",
    yaml: "- name: Example Hosting\n  roles: [service_provider, supplier]\n  website: https://example.com\n  support_email: support@example.com\n",
  },
  people: {
    csv: "Name;Email;Department;Company\nAlex Example;alex@example.com;IT;\n",
    yaml: "- {name: Alex Example, email: alex@example.com, department: IT}\n",
  },
}

type MasterEntity = keyof typeof EXAMPLE_MASTER

const masterNames: Record<MasterEntity, string> = {
  locations: "locations",
  companies: "companies",
  people: "people",
}

/** "Import" button for locations, companies or people (assets:write). */
export function MasterImportButton({ entity }: { entity: MasterEntity }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Upload /> Import
      </Button>
      {open && (
        <StructuredImportDialog
          title={`Import ${masterNames[entity]}`}
          description={
            entity === "locations"
              ? "One row per location with its path, e.g. Home / Office / Rack 1; missing parents are created. Columns as in the export; custom fields by label. Existing entries are updated, empty cells keep their value, nothing is deleted."
              : `Columns as in the export (or field keys); custom fields by label. ${entity === "people" ? "People are matched by email, else by name; companies are created when missing." : "Companies are matched by name."} Empty cells keep their value; nothing is deleted.`
          }
          formats={[
            { value: "csv", label: "CSV" },
            { value: "yaml", label: "YAML" },
            { value: "json", label: "JSON" },
          ]}
          example={EXAMPLE_MASTER[entity]}
          accept=".csv,.xlsx,.yaml,.yml,.json"
          run={async (request) =>
            (
              await AssetsService.importMasterData({
                path: { entity },
                body: {
                  text: request.text,
                  file: request.file,
                  format: request.format,
                  dry_run: request.dry_run,
                },
              })
            ).data
          }
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

/** Import and export of asset types with fields and models (assets:manage). */
export function TypeTransferButtons() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <ExportMenu
        name="asset-types"
        formats={[
          { value: "yaml", label: "YAML" },
          { value: "json", label: "JSON" },
        ]}
        fetch={async (format) =>
          (
            await AssetsService.exportDefinitions({
              query: { format },
              responseType: "blob",
            })
          ).data
        }
      />
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Upload /> Import
      </Button>
      {open && (
        <StructuredImportDialog
          title="Import asset types"
          description="Types with custom fields and models, and under field_sets: the custom fields of companies, people, locations, licenses, consumables, contracts and services, as YAML or JSON (same format as the export). Matched by key or name; new fields are added, existing ones replaced, nothing is deleted. Missing manufacturers are created."
          formats={[
            { value: "yaml", label: "YAML" },
            { value: "json", label: "JSON" },
          ]}
          example={{ yaml: EXAMPLE_TYPES }}
          accept=".yaml,.yml,.json"
          run={async (request) =>
            (
              await AssetsService.importDefinitions({
                body: {
                  text: request.text,
                  file: request.file,
                  format: request.format,
                  dry_run: request.dry_run,
                },
              })
            ).data
          }
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

const EXAMPLE_SERVICES = `services:
  - key: redis
    name: Redis
    kind: technical
    deployment: container
    container_image: redis:7
    runs_on: {asset: Unraid}       # asset by name, hostname or asset tag
  - key: db
    name: PostgreSQL
    kind: technical
    deployment: container
    container_image: postgres:16
    runs_on: {asset: Unraid}
  - key: netbox
    name: NetBox
    url: https://netbox.example.com
    depends_on: [redis, {service: db, note: database netbox}]
    runs_on: {asset: Unraid}
    part_of: documentation         # the business service consists of NetBox
  - key: documentation
    name: Documentation
    kind: business
    catalog_visible: true
    catalog_category: Infrastructure
`

const EXAMPLE_CONSUMABLES = {
  csv: "Name;Category;Unit;Minimum stock;Part number;Manufacturer;Stock: Home / Store\nNozzle 0.4 mm;Nozzle;pcs;5;N-04;Example;10\nPEI sheet 235;Build plate;pcs;1;;;2\n",
  yaml: "- name: Nozzle 0.4 mm\n  category: Nozzle\n  min_stock: 5\n  part_number: N-04\n  stock: {Home / Store: 10, Home / Office: 2}\n",
}

const DOCUMENT_FORMATS = [
  { value: "yaml" as const, label: "YAML" },
  { value: "json" as const, label: "JSON" },
]

/** Export and import of services with their relations (YAML/JSON). */
export function ServiceTransferButtons() {
  const { can } = useAuth()
  const [open, setOpen] = useState(false)
  return (
    <>
      <ExportMenu
        name="services"
        formats={DOCUMENT_FORMATS}
        fetch={async (format) =>
          (
            await AssetsService.exportServices({
              query: { format },
              responseType: "blob",
            })
          ).data
        }
      />
      {can("assets:write") && (
        <Button variant="outline" onClick={() => setOpen(true)}>
          <Upload /> Import
        </Button>
      )}
      {open && (
        <StructuredImportDialog
          title="Import services"
          description="Services are matched by key and environment; fields left out keep their values. Relations per kind (runs_on, depends_on, part_of, …) point to services by key or to assets with {asset: name}; they are added, never removed. Duplicates are skipped, cycles refused."
          formats={DOCUMENT_FORMATS}
          example={{ yaml: EXAMPLE_SERVICES }}
          accept=".yaml,.yml,.json"
          run={async (request) =>
            (
              await AssetsService.importServices({
                body: {
                  text: request.text,
                  file: request.file,
                  format: request.format,
                  dry_run: request.dry_run,
                },
              })
            ).data
          }
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

/** Export and import of consumables with stock per location. */
export function ConsumableTransferButtons() {
  const { can } = useAuth()
  const [open, setOpen] = useState(false)
  return (
    <>
      <ExportMenu
        name="consumables"
        fetch={async (format) =>
          (
            await AssetsService.exportConsumables({
              query: { format },
              responseType: "blob",
            })
          ).data
        }
      />
      {can("assets:write") && (
        <Button variant="outline" onClick={() => setOpen(true)}>
          <Upload /> Import
        </Button>
      )}
      {open && (
        <StructuredImportDialog
          title="Import consumables"
          description="Matched by part number, else by name; empty cells keep their value. Columns “Stock: <location path>” (YAML: stock: {Store: 10}) set the counted stock with an inventory booking; missing locations and companies are created."
          formats={[
            { value: "csv", label: "CSV" },
            { value: "yaml", label: "YAML" },
            { value: "json", label: "JSON" },
          ]}
          example={EXAMPLE_CONSUMABLES}
          accept=".csv,.xlsx,.yaml,.yml,.json"
          run={async (request) =>
            (
              await AssetsService.importConsumables({
                body: {
                  text: request.text,
                  file: request.file,
                  format: request.format,
                  dry_run: request.dry_run,
                },
              })
            ).data
          }
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}
