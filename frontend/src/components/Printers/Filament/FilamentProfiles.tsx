import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Lock, Nfc, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react"
import { useState } from "react"
import {
  type FilamentProfilePublic,
  FilamentsService,
  type ProfileValues,
} from "@/client"
import {
  filamentsReadFilamentProfilesOptions,
  filamentsReadFilamentProfilesQueryKey,
  spoolInventoryReadLocalSpoolsQueryKey,
  spoolInventoryReadSpoolsQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { EmptyState } from "@/components/Common/EmptyState"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import {
  Swatch,
  useFilamentLibrary,
} from "@/components/Printers/Filament/Filament"
import {
  NfcReadButton,
  ProfileTagDialog,
  ReadTagButton,
} from "@/components/Printers/Nfc/FilamentTags"
import {
  ReaderActionsButton,
  RecentScansButton,
} from "@/components/Printers/Nfc/TagScans"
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
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { getErrorDetail, handleError } from "@/utils"

type Field = keyof ProfileValues
type FieldSpec = {
  name: Field
  label: string
  kind?: "text" | "number"
  step?: string
}

const GROUPS: { title: string; fields: FieldSpec[] }[] = [
  {
    title: "Filament",
    fields: [
      { name: "name", label: "Name", kind: "text" },
      { name: "manufacturer", label: "Manufacturer", kind: "text" },
      { name: "material", label: "Material", kind: "text" },
      { name: "color_name", label: "Color", kind: "text" },
      { name: "color_hex", label: "Color hex", kind: "text" },
      { name: "sku", label: "Article number", kind: "text" },
      { name: "diameter_mm", label: "Diameter (mm)", step: "0.01" },
      { name: "density", label: "Density (g/cm³)", step: "0.01" },
    ],
  },
  {
    title: "Temperatures (°C)",
    fields: [
      { name: "nozzle_temp_min", label: "Nozzle min" },
      { name: "nozzle_temp_max", label: "Nozzle max" },
      { name: "bed_temp_min", label: "Bed min" },
      { name: "bed_temp_max", label: "Bed max" },
      { name: "chamber_temp", label: "Chamber" },
    ],
  },
  {
    title: "Cooling and drying",
    fields: [
      { name: "fan_min_percent", label: "Fan min (%)" },
      { name: "fan_max_percent", label: "Fan max (%)" },
      { name: "drying_temp", label: "Drying temperature (°C)" },
      { name: "drying_hours", label: "Drying time (h)", step: "0.5" },
    ],
  },
  {
    title: "Tuning",
    fields: [
      {
        name: "max_volumetric_speed",
        label: "Max volumetric speed (mm³/s)",
        step: "0.1",
      },
      { name: "flow_ratio", label: "Flow ratio", step: "0.001" },
      { name: "pressure_advance", label: "Pressure advance", step: "0.001" },
    ],
  },
  {
    title: "Spool and price",
    fields: [
      { name: "filament_weight_g", label: "Filament weight (g)" },
      { name: "spool_weight_g", label: "Empty spool (g)" },
      { name: "price_per_kg", label: "Price per kg", step: "0.01" },
    ],
  },
]
const FIELDS = GROUPS.flatMap((group) => group.fields)
const REQUIRED: Field[] = ["name", "material", "diameter_mm"]

const range = (low?: number | null, high?: number | null, unit = "") => {
  if (low == null && high == null) return "—"
  if (low == null || high == null || low === high)
    return `${low ?? high}${unit}`
  return `${low}–${high}${unit}`
}

/** Filament profiles: local, or synced from FilaMan/Spoolman (superusers). */
export function FilamentProfiles() {
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const query = useQuery(filamentsReadFilamentProfilesOptions())
  const [prefill, setPrefill] = useState<Record<string, unknown> | null>(null)
  const [editing, setEditing] = useState<FilamentProfilePublic | "new" | null>(
    null,
  )
  const refresh = () =>
    cache.invalidateQueries({
      queryKey: filamentsReadFilamentProfilesQueryKey(),
    })
  const sync = useMutation({
    mutationFn: async () =>
      (await FilamentsService.syncFilamentProfiles()).data,
    onSuccess: (data) => {
      showSuccessToast(
        `${data.created} added, ${data.updated} updated, ${data.removed} removed`,
      )
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const remove = useMutation({
    mutationFn: async (id: string) =>
      FilamentsService.deleteFilamentProfile({ path: { profile_id: id } }),
    onSuccess: () => {
      showSuccessToast("Profile deleted")
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const label = query.data?.label
  return (
    <section aria-labelledby="filament-profiles" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 id="filament-profiles" className="text-lg font-semibold">
            Filament profiles
          </h2>
          <p className="text-sm text-muted-foreground">
            {label
              ? `${label} leads: filaments are created there. Fields marked with a lock are changed in ${label}; values ${label} does not store are kept here.`
              : "Print settings per filament product, used for tags and slicer presets."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <RecentScansButton />
          <ReaderActionsButton />
          <NfcReadButton
            profiles={query.data?.profiles ?? []}
            canCreate={!label}
            onCreate={(values) => {
              setPrefill(values)
              setEditing("new")
            }}
          />
          <ReadTagButton
            profiles={query.data?.profiles ?? []}
            canCreate={!label}
            onCreate={(values) => {
              setPrefill(values)
              setEditing("new")
            }}
          />
          {label ? (
            <LoadingButton
              variant="outline"
              loading={sync.isPending}
              onClick={() => sync.mutate()}
            >
              <RefreshCw /> Sync from {label}
            </LoadingButton>
          ) : (
            <Button onClick={() => setEditing("new")}>
              <Plus /> New profile
            </Button>
          )}
        </div>
      </div>
      <QueryState
        pending={query.isPending}
        error={query.isError}
        loadingMessage="Loading filament profiles…"
        errorMessage="Unable to load filament profiles."
        onRetry={() => void query.refetch()}
      />
      {query.data?.profiles.length === 0 && (
        <EmptyState
          title="No filament profiles yet"
          description={
            label
              ? `Sync to load the filaments from ${label}.`
              : "Add the filaments you print with and their settings."
          }
        />
      )}
      {!!query.data?.profiles.length && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Filament</TableHead>
              <TableHead>Material</TableHead>
              <TableHead>Nozzle</TableHead>
              <TableHead>Bed</TableHead>
              <TableHead>Drying</TableHead>
              <TableHead>Flow / PA</TableHead>
              <TableHead>
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {query.data.profiles.map((profile) => (
              <TableRow key={profile.id}>
                <TableCell>
                  <span className="inline-flex items-center gap-2">
                    <Swatch hex={profile.color_hex ?? null} />
                    <span>
                      <span className="block font-medium">{profile.title}</span>
                      {profile.sku && (
                        <span className="block text-xs text-muted-foreground">
                          {profile.sku}
                        </span>
                      )}
                    </span>
                  </span>
                </TableCell>
                <TableCell>
                  <Badge variant="secondary">{profile.material}</Badge>
                </TableCell>
                <TableCell className="tabular-nums">
                  {range(
                    profile.nozzle_temp_min,
                    profile.nozzle_temp_max,
                    " °C",
                  )}
                </TableCell>
                <TableCell className="tabular-nums">
                  {range(profile.bed_temp_min, profile.bed_temp_max, " °C")}
                </TableCell>
                <TableCell className="tabular-nums">
                  {profile.drying_temp != null
                    ? `${profile.drying_temp} °C${profile.drying_hours != null ? ` · ${profile.drying_hours} h` : ""}`
                    : "—"}
                </TableCell>
                <TableCell className="tabular-nums">
                  {[profile.flow_ratio, profile.pressure_advance]
                    .map((value) => value ?? "—")
                    .join(" / ")}
                </TableCell>
                <TableCell className="text-right">
                  <ProfileActions
                    profile={profile}
                    onDelete={
                      profile.provider
                        ? undefined
                        : async () => {
                            if (
                              await confirm({
                                title: `Delete ${profile.name}?`,
                                confirmLabel: "Delete profile",
                                destructive: true,
                              })
                            )
                              remove.mutate(profile.id)
                          }
                    }
                    deleting={remove.isPending}
                  />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {editing && (
        <ProfileDialog
          profile={editing === "new" ? null : editing}
          initialValues={editing === "new" ? prefill : null}
          providerLabel={label ?? null}
          onClose={() => {
            setEditing(null)
            setPrefill(null)
          }}
          onSaved={() => {
            setEditing(null)
            setPrefill(null)
            void refresh()
          }}
        />
      )}
    </section>
  )
}

/**
 * NFC tag and edit buttons of one profile with their dialogs; shown in the
 * profile list and next to the matched profile of a spool.
 */
/** Profile dialogs opened from elsewhere (e.g. a spool's action menu). */
export function ProfileDialogs({
  profile,
  dialog,
  onClose,
}: {
  profile: FilamentProfilePublic
  dialog: "tag" | "edit" | null
  onClose: () => void
}) {
  const cache = useQueryClient()
  const profiles = useQuery(filamentsReadFilamentProfilesOptions())
  if (dialog === "edit")
    return (
      <ProfileDialog
        profile={profile}
        providerLabel={profiles.data?.label ?? null}
        onClose={onClose}
        onSaved={() => {
          onClose()
          // Spools show profile values (local spools inherit them).
          void invalidate(cache, [
            filamentsReadFilamentProfilesQueryKey(),
            allOf(spoolInventoryReadSpoolsQueryKey),
            allOf(spoolInventoryReadLocalSpoolsQueryKey),
          ])
        }}
      />
    )
  if (dialog === "tag")
    return <ProfileTagDialog profile={profile} onClose={onClose} />
  return null
}

/** Row actions of a profile: NFC tag, edit and (local profiles) delete. */
export function ProfileActions({
  profile,
  onDelete,
  deleting = false,
}: {
  profile: FilamentProfilePublic
  onDelete?: () => void
  deleting?: boolean
}) {
  const [dialog, setDialog] = useState<"tag" | "edit" | null>(null)
  return (
    <>
      <RowActionsMenu
        label={`Actions for ${profile.title}`}
        actions={[
          { label: "NFC tag", icon: <Nfc />, onSelect: () => setDialog("tag") },
          {
            label: "Edit",
            icon: <Pencil />,
            onSelect: () => setDialog("edit"),
          },
          {
            label: "Delete",
            icon: <Trash2 />,
            destructive: true,
            disabled: deleting,
            onSelect: onDelete,
            hidden: !onDelete,
          },
        ]}
      />
      <ProfileDialogs
        profile={profile}
        dialog={dialog}
        onClose={() => setDialog(null)}
      />
    </>
  )
}

type FormValues = Record<Field, string>

function toForm(
  profile: FilamentProfilePublic | null,
  initialValues?: Record<string, unknown> | null,
): FormValues {
  const values = {} as FormValues
  for (const { name } of FIELDS) {
    const value = profile ? profile[name] : initialValues?.[name]
    values[name] = value == null ? "" : String(value)
  }
  values.notes = profile?.notes ?? ""
  if (!profile && !values.diameter_mm) values.diameter_mm = "1.75"
  return values
}

function fromForm(values: FormValues): ProfileValues {
  const result: Record<string, string | number | null> = {}
  for (const { name, kind } of FIELDS) {
    const raw = values[name].trim()
    result[name] =
      kind === "text" ? raw || null : raw === "" ? null : Number(raw)
  }
  result.notes = values.notes
  return result as unknown as ProfileValues
}

function ProfileDialog({
  profile,
  initialValues,
  providerLabel,
  onClose,
  onSaved,
}: {
  profile: FilamentProfilePublic | null
  initialValues?: Record<string, unknown> | null
  providerLabel: string | null
  onClose: () => void
  onSaved: () => void
}) {
  const library = useFilamentLibrary()
  const { showSuccessToast } = useCustomToast()
  const initial = toForm(profile, initialValues)
  const [values, setValues] = useState(initial)
  const locked = new Set(profile?.locked_fields ?? [])
  const synced = new Set(profile?.synced_fields ?? [])
  const save = useMutation({
    mutationFn: async () => {
      const body = fromForm(values)
      if (!profile)
        return (await FilamentsService.createFilamentProfile({ body })).data
      // Send changed fields only: inventory fields go to the inventory.
      const before = fromForm(initial)
      const changes = Object.fromEntries(
        Object.entries(body).filter(
          ([key, value]) => before[key as Field] !== value,
        ),
      )
      return (
        await FilamentsService.updateFilamentProfile({
          path: { profile_id: profile.id },
          body: changes,
        })
      ).data
    },
    onSuccess: () => {
      showSuccessToast(profile ? "Profile saved" : "Profile added")
      onSaved()
    },
  })
  const detail = getErrorDetail(save.error)
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>
            {profile ? `Edit ${profile.name}` : "New filament profile"}
          </DialogTitle>
          <DialogDescription>
            {providerLabel && profile?.provider
              ? `Fields stored in ${providerLabel} are saved there; locked fields are changed in ${providerLabel}.`
              : "Empty fields are unknown."}
          </DialogDescription>
        </DialogHeader>
        <form
          id="filament-profile-form"
          className="space-y-6"
          onSubmit={(event) => {
            event.preventDefault()
            save.mutate()
          }}
        >
          <datalist id="filament-profile-materials">
            {library.data?.types.map((type) => (
              <option key={type.id} value={type.name} />
            ))}
          </datalist>
          <fieldset disabled={save.isPending} className="space-y-6">
            {GROUPS.map((group) => (
              <div key={group.title} className="space-y-3">
                <h3 className="text-sm font-medium">{group.title}</h3>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {group.fields.map(({ name, label, kind, step }) => {
                    const id = `profile-${name}`
                    const isLocked = locked.has(name)
                    return (
                      <div key={name} className="space-y-1.5">
                        <Label htmlFor={id} className="gap-1">
                          {label}
                          {isLocked && (
                            <Lock
                              aria-label={`Changed in ${providerLabel}`}
                              className="size-3 text-muted-foreground"
                            />
                          )}
                          {!isLocked &&
                            profile?.provider &&
                            !synced.has(name) && (
                              <span className="text-xs font-normal text-muted-foreground">
                                (local)
                              </span>
                            )}
                        </Label>
                        <Input
                          id={id}
                          type={kind === "text" ? "text" : "number"}
                          step={kind === "text" ? undefined : (step ?? "1")}
                          min={kind === "text" ? undefined : 0}
                          list={
                            name === "material"
                              ? "filament-profile-materials"
                              : undefined
                          }
                          placeholder={
                            name === "color_hex" ? "#F7B30F" : undefined
                          }
                          required={REQUIRED.includes(name)}
                          disabled={isLocked}
                          value={values[name]}
                          onChange={(event) =>
                            setValues({ ...values, [name]: event.target.value })
                          }
                        />
                      </div>
                    )
                  })}
                </div>
              </div>
            ))}
            <div className="space-y-1.5">
              <Label htmlFor="profile-notes">
                Notes
                {profile?.provider && (
                  <span className="text-xs font-normal text-muted-foreground">
                    (local)
                  </span>
                )}
              </Label>
              <Textarea
                id="profile-notes"
                maxLength={4000}
                value={values.notes}
                onChange={(event) =>
                  setValues({ ...values, notes: event.target.value })
                }
              />
            </div>
          </fieldset>
          {save.isError && (
            <ErrorNotice>
              {detail ?? "Unable to save the profile. Check the values."}
            </ErrorNotice>
          )}
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={save.isPending}>
            Cancel
          </Button>
          <LoadingButton
            type="submit"
            form="filament-profile-form"
            loading={save.isPending}
          >
            Save
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
