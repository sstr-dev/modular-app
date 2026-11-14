import { useMutation, useQuery } from "@tanstack/react-query"
import { FileDown, Nfc, Upload } from "lucide-react"
import { useRef, useState } from "react"
import {
  type FilamentProfilePublic,
  FilamentsService,
  type NfcReader,
  NfcService,
  type NfcTag,
  type TagReading,
} from "@/client"
import {
  filamentsPreviewOpenprinttagOptions,
  nfcReadersOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { downloadBlob } from "@/components/Common/CsvExportButton"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import { Progress } from "@/components/ui/progress"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { Swatch } from "./Filament"

const CAPACITIES = [
  { value: 312, label: "ICODE SLIX2 (312 bytes)" },
  { value: 104, label: "ICODE SLIX (104 bytes)" },
  { value: 2040, label: "Large NFC-V tag (2040 bytes)" },
]

// Readable labels for the tag fields shown first; others follow by name.
const LABELS: Record<string, string> = {
  brand_name: "Brand",
  material_name: "Material name",
  material_type: "Material type",
  material_class: "Class",
  primary_color: "Color",
  density: "Density (g/cm³)",
  filament_diameter: "Diameter (mm)",
  min_print_temperature: "Nozzle min (°C)",
  max_print_temperature: "Nozzle max (°C)",
  min_bed_temperature: "Bed min (°C)",
  max_bed_temperature: "Bed max (°C)",
  chamber_temperature: "Chamber (°C)",
  drying_temperature: "Drying (°C)",
  drying_time: "Drying time (min)",
  nominal_netto_full_weight: "Filament weight (g)",
  actual_netto_full_weight: "Actual weight (g)",
  empty_container_weight: "Empty spool (g)",
  brand_specific_package_id: "Article number",
  consumed_weight: "Consumed (g)",
}

function fieldLabel(name: string) {
  return LABELS[name] ?? name.replaceAll("_", " ")
}

function display(name: string, value: unknown) {
  if (Array.isArray(value)) return value.join(", ")
  if (
    (name.endsWith("_date") || name.endsWith("_time")) &&
    name !== "drying_time"
  )
    return typeof value === "number"
      ? new Date(value * 1000).toLocaleString()
      : String(value)
  return String(value)
}

function FieldList({ values }: { values: Record<string, unknown> }) {
  const names = Object.keys(values).sort((a, b) => {
    const order = Object.keys(LABELS)
    const ia = order.indexOf(a)
    const ib = order.indexOf(b)
    return (ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib) || a.localeCompare(b)
  })
  return (
    <dl className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-[auto_1fr]">
      {names.map((name) => (
        <div key={name} className="contents">
          <dt className="text-muted-foreground">{fieldLabel(name)}</dt>
          <dd className="inline-flex items-center gap-2 break-all">
            {name === "primary_color" && typeof values[name] === "string" && (
              <Swatch hex={(values[name] as string).slice(0, 7)} />
            )}
            {display(name, values[name])}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** OpenPrintTag content of a profile and the tag image download. */
export function ProfileTagDialog({
  profile,
  onClose,
}: {
  profile: FilamentProfilePublic
  onClose: () => void
}) {
  const [capacity, setCapacity] = useState(312)
  const { showErrorToast } = useCustomToast()
  const preview = useQuery({
    ...filamentsPreviewOpenprinttagOptions({
      path: { profile_id: profile.id },
      query: { capacity },
    }),
    retry: false,
  })
  const download = useMutation({
    mutationFn: async () =>
      (
        await FilamentsService.downloadOpenprinttag({
          path: { profile_id: profile.id },
          query: { capacity },
          responseType: "blob",
        })
      ).data as Blob,
    onSuccess: (data) =>
      downloadBlob(data, `${profile.name.replaceAll(/[^\w.-]+/g, "-")}.bin`),
    onError: handleError.bind(showErrorToast),
  })
  const error = preview.error as { response?: { data?: { detail?: unknown } } }
  const detail = error?.response?.data?.detail
  const data = preview.data
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>OpenPrintTag: {profile.name}</DialogTitle>
          <DialogDescription>
            Standard fields of the profile for an NFC-V tag. Fan, flow ratio,
            pressure advance and price are not part of the specification. Write
            the image with an NFC tool; the tag is matched to this profile by
            brand and material name.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          <Label htmlFor="tag-capacity">Tag</Label>
          <NativeSelect
            id="tag-capacity"
            value={capacity}
            onChange={(event) => setCapacity(Number(event.target.value))}
          >
            {CAPACITIES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </NativeSelect>
        </div>
        {preview.isPending && (
          <QueryState
            pending
            error={false}
            loadingMessage="Encoding…"
            errorMessage="Unable to encode the tag."
          />
        )}
        {preview.isError && (
          <ErrorNotice>
            {typeof detail === "string" ? detail : "Unable to encode the tag."}
          </ErrorNotice>
        )}
        {data && (
          <div className="space-y-4">
            <div className="space-y-1">
              <div className="flex justify-between text-xs text-muted-foreground">
                <span>Main section</span>
                <span>
                  {data.main_bytes} of {data.main_room} bytes
                </span>
              </div>
              <Progress value={(data.main_bytes / data.main_room) * 100} />
            </div>
            {data.missing.length > 0 && (
              <p className="text-sm text-muted-foreground">
                Missing in the profile: {data.missing.join(", ")}.
              </p>
            )}
            <FieldList values={data.main as Record<string, unknown>} />
            {data.material_uuid && (
              <p className="font-mono text-xs text-muted-foreground">
                material_uuid {data.material_uuid}
              </p>
            )}
          </div>
        )}
        <DialogFooter className="flex-wrap gap-2">
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          <LoadingButton
            variant="outline"
            loading={download.isPending}
            disabled={!data}
            onClick={() => download.mutate()}
          >
            <FileDown /> Download image
          </LoadingButton>
          <WriteTagButton profile={profile} disabled={!data} />
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Upload a tag dump and show its content and the matching profile. */
export function ReadTagButton({
  profiles,
  canCreate,
  onCreate,
}: {
  profiles: FilamentProfilePublic[]
  canCreate: boolean
  onCreate: (values: Record<string, unknown>) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [reading, setReading] = useState<TagReading | null>(null)
  const { showErrorToast } = useCustomToast()
  const read = useMutation({
    mutationFn: async (file: File) =>
      (await FilamentsService.readOpenprinttag({ body: { file } })).data,
    onSuccess: setReading,
    onError: handleError.bind(showErrorToast),
  })
  return (
    <>
      <input
        ref={input}
        type="file"
        accept=".bin,.nfc,.txt,application/octet-stream"
        className="hidden"
        aria-label="Tag dump file"
        onChange={(event) => {
          const file = event.target.files?.[0]
          if (file) read.mutate(file)
          event.target.value = ""
        }}
      />
      <LoadingButton
        variant="outline"
        loading={read.isPending}
        onClick={() => input.current?.click()}
      >
        <Upload /> Read tag dump
      </LoadingButton>
      {reading && (
        <TagReadingDialog
          reading={reading}
          profiles={profiles}
          canCreate={canCreate}
          onCreate={onCreate}
          onClose={() => setReading(null)}
        />
      )}
    </>
  )
}

function detailOf(error: unknown): string | undefined {
  const detail = (error as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail
  return typeof detail === "string" ? detail : undefined
}

/** Content of a tag (from a dump or a reader) and the matching profile. */
function TagReadingDialog({
  reading,
  tag,
  profiles,
  canCreate,
  onCreate,
  onClose,
}: {
  reading: TagReading | null
  tag?: NfcTag
  profiles: FilamentProfilePublic[]
  canCreate: boolean
  onCreate: (values: Record<string, unknown>) => void
  onClose: () => void
}) {
  const match = profiles.find((item) => item.id === reading?.profile_id)
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>OpenPrintTag</DialogTitle>
          <DialogDescription>
            {!reading ? (
              tag?.blank ? (
                "The tag is empty."
              ) : (
                `Not an OpenPrintTag: ${tag?.format_error ?? "unknown format"}`
              )
            ) : match ? (
              <>
                Matches profile <strong>{match.name}</strong>.
              </>
            ) : (
              "No matching filament profile."
            )}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {tag && (
            <p className="font-mono text-xs text-muted-foreground">
              UID {tag.uid} · {tag.memory_bytes} bytes
              {tag.reader ? ` · ${tag.reader}` : ""}
            </p>
          )}
          {reading && (
            <>
              {reading.remaining_weight_g != null && (
                <Badge variant="secondary">
                  Remaining {reading.remaining_weight_g} g
                </Badge>
              )}
              <FieldList values={reading.main as Record<string, unknown>} />
              {reading.aux && Object.keys(reading.aux).length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-sm font-medium">Usage data (aux)</h3>
                  <FieldList values={reading.aux as Record<string, unknown>} />
                </div>
              )}
              {reading.uris.map((uri) => (
                <p key={uri} className="text-sm break-all">
                  Link on the tag: <span className="font-mono">{uri}</span>
                </p>
              ))}
              {Object.keys(reading.unknown).length > 0 && (
                <p className="text-xs text-muted-foreground">
                  Keys not in the specification:{" "}
                  {Object.entries(reading.unknown)
                    .flatMap(([section, keys]) =>
                      Object.keys(keys).map((key) => `${section}.${key}`),
                    )
                    .join(", ")}
                </p>
              )}
              <p className="text-xs text-muted-foreground">
                Tag {reading.capacity} bytes; main section{" "}
                {reading.regions.main?.used} of {reading.regions.main?.size}{" "}
                bytes.
              </p>
            </>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          {reading && !match && canCreate && (
            <Button
              onClick={() => {
                const values = reading.suggested_profile as Record<
                  string,
                  unknown
                >
                onClose()
                onCreate(values)
              }}
            >
              Create profile from tag
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** NFC readers on agents (module `nfc`). */
export function useNfcReaders() {
  const { can } = useAuth()
  return useQuery({
    ...nfcReadersOptions(),
    enabled: can("printers:read"),
    staleTime: 30_000,
  })
}

function ReaderSelect({
  readers,
  value,
  onChange,
}: {
  readers: NfcReader[]
  value: string
  onChange: (id: string) => void
}) {
  if (readers.length < 2) return null
  return (
    <NativeSelect
      aria-label="NFC reader"
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className="w-48"
    >
      {readers.map((reader) => (
        <option key={reader.instance_id} value={reader.instance_id}>
          {reader.name} ({reader.agent_name})
        </option>
      ))}
    </NativeSelect>
  )
}

/** Read the tag on an agent's NFC reader. */
export function NfcReadButton({
  profiles,
  canCreate,
  onCreate,
}: {
  profiles: FilamentProfilePublic[]
  canCreate: boolean
  onCreate: (values: Record<string, unknown>) => void
}) {
  const readers = useNfcReaders()
  const usable = (readers.data ?? []).filter((reader) => reader.can_read)
  const [selected, setSelected] = useState("")
  const [tag, setTag] = useState<NfcTag | null>(null)
  const { showErrorToast } = useCustomToast()
  const instance = selected || usable[0]?.instance_id
  const read = useMutation({
    mutationFn: async () =>
      (await NfcService.read({ path: { instance_id: instance ?? "" } })).data,
    onSuccess: setTag,
    onError: (error) =>
      showErrorToast(detailOf(error) ?? "Unable to read the tag"),
  })
  if (!usable.length) return null
  return (
    <>
      <ReaderSelect
        readers={usable}
        value={instance ?? ""}
        onChange={setSelected}
      />
      <LoadingButton
        variant="outline"
        loading={read.isPending}
        onClick={() => read.mutate()}
      >
        <Nfc /> Read tag
      </LoadingButton>
      {tag && (
        <TagReadingDialog
          reading={tag.reading ?? null}
          tag={tag}
          profiles={profiles}
          canCreate={canCreate}
          onCreate={onCreate}
          onClose={() => setTag(null)}
        />
      )}
    </>
  )
}

/** Write a profile to the tag on an agent's NFC reader. */
function WriteTagButton({
  profile,
  disabled,
}: {
  profile: FilamentProfilePublic
  disabled?: boolean
}) {
  const { can } = useAuth()
  const confirm = useConfirm()
  const readers = useNfcReaders()
  const usable = (readers.data ?? []).filter((reader) => reader.can_write)
  const [selected, setSelected] = useState("")
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const instance = selected || usable[0]?.instance_id
  const write = useMutation({
    mutationFn: async (overwrite: boolean) =>
      (
        await NfcService.write({
          path: { instance_id: instance ?? "" },
          body: { profile_id: profile.id, overwrite },
        })
      ).data,
    onSuccess: (tag) =>
      showSuccessToast(
        `Tag ${tag.uid} written (${tag.written_blocks?.length ?? 0} blocks changed)`,
      ),
    onError: async (error, overwrite) => {
      const detail = detailOf(error)
      if (!overwrite && detail?.includes("overwrite")) {
        if (
          await confirm({
            title: "Overwrite the tag?",
            description:
              "The tag already holds data. It is replaced by this profile.",
            confirmLabel: "Overwrite",
            destructive: true,
          })
        )
          write.mutate(true)
        return
      }
      showErrorToast(detail ?? "Unable to write the tag")
    },
  })
  if (!usable.length || !can("printers:operate")) return null
  return (
    <>
      <ReaderSelect
        readers={usable}
        value={instance ?? ""}
        onChange={setSelected}
      />
      <LoadingButton
        loading={write.isPending}
        disabled={disabled}
        onClick={() => write.mutate(false)}
      >
        <Nfc /> Write to tag
      </LoadingButton>
    </>
  )
}
