import { useMutation, useQuery } from "@tanstack/react-query"
import { FileDown, Nfc, Upload } from "lucide-react"
import { useRef, useState } from "react"
import {
  type FilamentProfilePublic,
  FilamentsService,
  type NfcReader,
  NfcService,
  type NfcTag,
  type Spool,
  type TagFormatInfo,
  type TagFormatKey,
  type TagReading,
  type WriteRequest,
} from "@/client"
import {
  filamentsListTagFormatsOptions,
  filamentsPreviewTagOptions,
  nfcReadersOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { downloadBlob } from "@/components/Common/CsvExportButton"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Swatch } from "@/components/Printers/Filament/Filament"
import { useHoldScans } from "@/components/Printers/Nfc/scanHolds"
import { TagOwnerPanel } from "@/components/Printers/Nfc/TagAssignment"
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
import { getErrorDetail, handleError } from "@/utils"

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
  // OpenSpool
  brand: "Brand",
  type: "Material type",
  subtype: "Subtype",
  color_hex: "Color",
  min_temp: "Nozzle min (°C)",
  max_temp: "Nozzle max (°C)",
  // FilaMan
  spool_id: "FilaMan spool",
  sm_id: "FilaMan spool (old key)",
  location_id: "Storage location",
}

// Formats that are not offered for profiles (FilaMan tags name a spool).
const FORMAT_NAMES: Record<string, string> = { filaman: "FilaMan" }

const COLOR_FIELDS = new Set(["primary_color", "color_hex"])

function swatchHex(value: string) {
  const hex = value.replace(/^#/, "").slice(0, 6)
  return `#${hex}`
}

/** Tag formats a profile can be written as (OpenPrintTag, OpenSpool, ...). */
function useTagFormats() {
  return useQuery({ ...filamentsListTagFormatsOptions(), staleTime: Infinity })
}

function formatLabel(formats: TagFormatInfo[] | undefined, key: string) {
  return (
    formats?.find((item) => item.key === key)?.label ?? FORMAT_NAMES[key] ?? key
  )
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
            {COLOR_FIELDS.has(name) && typeof values[name] === "string" && (
              <Swatch hex={swatchHex(values[name] as string)} />
            )}
            {display(name, values[name])}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** Tag content of a profile in a format, download and writing. */
export function ProfileTagDialog({
  profile,
  onClose,
}: {
  profile: FilamentProfilePublic
  onClose: () => void
}) {
  const formats = useTagFormats()
  const [formatKey, setFormatKey] = useState<TagFormatKey>("openprinttag")
  const [sizes, setSizes] = useState<Partial<Record<TagFormatKey, number>>>({})
  const tagFormat = formats.data?.find((item) => item.key === formatKey)
  const capacity = sizes[formatKey] ?? tagFormat?.default_capacity
  const { showErrorToast } = useCustomToast()
  const preview = useQuery({
    ...filamentsPreviewTagOptions({
      path: { profile_id: profile.id, tag_format: formatKey },
      query: { capacity },
    }),
    enabled: capacity !== undefined,
    retry: false,
  })
  const download = useMutation({
    mutationFn: async () =>
      (
        await FilamentsService.downloadTag({
          path: { profile_id: profile.id, tag_format: formatKey },
          query: { capacity },
          responseType: "blob",
        })
      ).data as Blob,
    onSuccess: (data) =>
      downloadBlob(
        data,
        `${profile.name.replaceAll(/[^\w.-]+/g, "-")}.${tagFormat?.download_extension ?? "bin"}`,
      ),
    onError: handleError.bind(showErrorToast),
  })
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
          <DialogTitle>NFC tag: {profile.title}</DialogTitle>
          <DialogDescription>
            {tagFormat?.description ?? "Profile fields for an NFC tag."}
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="tag-format">Format</Label>
            <NativeSelect
              id="tag-format"
              value={formatKey}
              onChange={(event) =>
                setFormatKey(event.target.value as TagFormatKey)
              }
            >
              {(formats.data ?? []).map((item) => (
                <option key={item.key} value={item.key}>
                  {item.label}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="space-y-2">
            <Label htmlFor="tag-capacity">Tag</Label>
            <NativeSelect
              id="tag-capacity"
              value={capacity ?? ""}
              onChange={(event) =>
                setSizes({ ...sizes, [formatKey]: Number(event.target.value) })
              }
            >
              {(tagFormat?.sizes ?? []).map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </NativeSelect>
          </div>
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
            {getErrorDetail(preview.error) ?? "Unable to encode the tag."}
          </ErrorNotice>
        )}
        {data && (
          <div className="space-y-4">
            <div className="space-y-1">
              <div className="flex justify-between text-xs text-muted-foreground">
                <span>
                  {formatKey === "openprinttag" ? "Main section" : "Tag data"}
                </span>
                <span>
                  {data.used_bytes} of {data.room_bytes} bytes
                </span>
              </div>
              <Progress value={(data.used_bytes / data.room_bytes) * 100} />
            </div>
            {data.missing.length > 0 && (
              <p className="text-sm text-muted-foreground">
                Missing in the profile: {data.missing.join(", ")}.
              </p>
            )}
            <FieldList values={data.fields as Record<string, unknown>} />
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
            <FileDown />{" "}
            {tagFormat?.download_extension === "json"
              ? "Download JSON"
              : "Download image"}
          </LoadingButton>
          <WriteTagButton
            body={{ profile_id: profile.id, tag_format: formatKey }}
            disabled={!data}
          />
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
      (await FilamentsService.readTagDump({ body: { file } })).data,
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

/** What a FilaMan tag names: a spool (found in FilaMan or not) or a location. */
function FilaManSummary({ reading }: { reading: TagReading }) {
  if (reading.location_id != null)
    return <>Storage location tag (FilaMan location {reading.location_id}).</>
  if (reading.spool)
    return (
      <>
        Spool tag of <strong>{reading.spool.title}</strong> (FilaMan spool{" "}
        {reading.spool.id}).
      </>
    )
  if (reading.spool_id != null)
    return (
      <>
        Spool tag of FilaMan spool {reading.spool_id}; not found (FilaMan is not
        the spool inventory, or unreachable).
      </>
    )
  return <>FilaMan tag without spool or location.</>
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
  const formats = useTagFormats()
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            {reading ? formatLabel(formats.data, reading.format) : "NFC tag"}
          </DialogTitle>
          <DialogDescription>
            {!reading ? (
              tag?.blank ? (
                "The tag is empty."
              ) : tag?.memory_bytes === 0 ? (
                tag.format_error
              ) : (
                `No known tag format: ${tag?.format_error ?? "unknown format"}`
              )
            ) : reading.format === "filaman" ? (
              <FilaManSummary reading={reading} />
            ) : match ? (
              <>
                Matches profile <strong>{match.title}</strong>.
              </>
            ) : (
              "No matching filament profile."
            )}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {tag && (
            <p className="font-mono text-xs text-muted-foreground">
              UID {tag.uid}
              {tag.tag_type ? ` · ${tag.tag_type}` : ""} · {tag.memory_bytes}{" "}
              bytes
              {tag.reader ? ` · ${tag.reader}` : ""}
            </p>
          )}
          {tag?.owner && (
            <TagOwnerPanel owner={tag.owner} profiles={profiles} />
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
                  Keys not in the format:{" "}
                  {Object.entries(reading.unknown)
                    .flatMap(([section, keys]) =>
                      Object.keys(keys).map((key) => `${section}.${key}`),
                    )
                    .join(", ")}
                </p>
              )}
              <p className="text-xs text-muted-foreground">
                Tag {reading.capacity} bytes
                {reading.regions.main
                  ? `; main section ${reading.regions.main.used} of ${reading.regions.main.size} bytes`
                  : ""}
                .
              </p>
            </>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          {reading &&
            !match &&
            canCreate &&
            Object.keys(reading.suggested_profile).length > 0 && (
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
      showErrorToast(getErrorDetail(error) ?? "Unable to read the tag"),
  })
  useHoldScans(read.isPending || !!tag)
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

/** Write a profile (or a FilaMan spool tag) to the tag on an NFC reader. */
function WriteTagButton({
  body,
  disabled,
}: {
  body: Pick<WriteRequest, "profile_id" | "spool_id" | "tag_format">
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
          body: { ...body, overwrite },
        })
      ).data,
    onSuccess: (tag) =>
      showSuccessToast(
        `Tag ${tag.uid} written (${tag.written_blocks?.length ?? 0} blocks changed)`,
      ),
    onError: async (error, overwrite) => {
      const detail = getErrorDetail(error)
      if (!overwrite && detail?.includes("overwrite")) {
        if (
          await confirm({
            title: "Overwrite the tag?",
            description:
              "The tag already holds data. It is replaced by the new content.",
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
  useHoldScans(write.isPending)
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

/** Write a FilaMan spool tag (spool id plus its profile's OpenSpool data). */
export function SpoolTagDialog({
  spool,
  onClose,
}: {
  spool: Spool
  onClose: () => void
}) {
  const readers = useNfcReaders()
  const usable = (readers.data ?? []).filter((reader) => reader.can_write)
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Write spool tag</DialogTitle>
          <DialogDescription>
            Writes a FilaMan tag for <strong>{spool.title}</strong> (spool{" "}
            {spool.id}) on an NTAG213/215/216: the spool id, and material, color
            and temperatures of its profile when they fit. FilaMan stations and
            OpenSpool readers understand it; the tag UID is also stored on the
            spool in FilaMan.
          </DialogDescription>
        </DialogHeader>
        <QueryState
          pending={readers.isPending}
          error={readers.isError}
          loadingMessage="Loading NFC readers…"
          errorMessage="Unable to load NFC readers."
          onRetry={() => void readers.refetch()}
        />
        {readers.data && !usable.length && (
          <ErrorNotice title="No NFC reader can write">
            Connect a spool station or an agent with an NFC reader that can
            write tags.
          </ErrorNotice>
        )}
        <DialogFooter className="flex-wrap gap-2">
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          <WriteTagButton
            body={{ spool_id: spool.id, tag_format: "filaman" }}
          />
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
