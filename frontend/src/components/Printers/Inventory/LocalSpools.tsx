import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Controller, useForm } from "react-hook-form"
import { z } from "zod"
import {
  type LocalSpoolPublic,
  type LocalSpoolValues,
  SpoolInventoryService,
} from "@/client"
import {
  spoolInventoryReadLocalSpoolsQueryKey,
  spoolInventoryReadSpoolsQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { TextField } from "@/components/Common/FormFields"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import {
  Swatch,
  useFilamentProfiles,
} from "@/components/Printers/Filament/Filament"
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
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

/** Spool life cycle as in FilaMan (local inventory uses the same keys). */
export const SPOOL_STATUS_KEYS = [
  "new",
  "opened",
  "drying",
  "active",
  "empty",
  "archived",
] as const
export const SPOOL_STATUS_LABELS: Record<string, string> = {
  new: "New",
  opened: "Opened",
  drying: "Drying",
  active: "Active",
  empty: "Empty",
  archived: "Archived",
}

const number = (max: number, positive = false) =>
  z
    .string()
    .trim()
    .refine(
      (value) =>
        value === "" ||
        (Number.isFinite(Number(value)) &&
          (positive ? Number(value) > 0 : Number(value) >= 0) &&
          Number(value) <= max),
      positive ? `Above 0, at most ${max}` : `0 to ${max}`,
    )

const schema = z.object({
  profile_id: z.string(),
  name: z.string().trim().max(128),
  vendor: z.string().trim().max(128),
  material: z.string().trim().max(64),
  color_hex: z
    .string()
    .trim()
    .refine(
      (value) => value === "" || /^#?[0-9a-fA-F]{6}$/.test(value),
      "Use a color like #1a2b3c",
    ),
  initial_weight: number(100_000),
  remaining_weight: number(100_000),
  spool_weight: number(10_000),
  diameter_mm: number(10, true),
  density: number(30, true),
  location: z.string().trim().max(128),
  price: number(100_000),
  notes: z.string().max(4000),
  status: z.enum(SPOOL_STATUS_KEYS),
})
type Values = z.infer<typeof schema>

const TEXT = ["name", "vendor", "material", "color_hex", "location"] as const
const NUMBERS = [
  "initial_weight",
  "remaining_weight",
  "spool_weight",
  "diameter_mm",
  "density",
  "price",
] as const

function toForm(spool: LocalSpoolPublic | null): Values {
  const stored = spool?.stored
  const values = {
    profile_id: stored?.profile_id ?? "",
    notes: stored?.notes ?? "",
    status: stored?.status ?? "new",
  } as Values
  for (const name of [...TEXT, ...NUMBERS])
    values[name] = stored?.[name] == null ? "" : String(stored[name])
  return values
}

function fromForm(values: Values): LocalSpoolValues {
  const result: LocalSpoolValues = {
    profile_id: values.profile_id || null,
    notes: values.notes,
    status: values.status,
  }
  for (const name of TEXT) result[name] = values[name] || null
  if (result.color_hex && !result.color_hex.startsWith("#"))
    result.color_hex = `#${result.color_hex}`
  for (const name of NUMBERS)
    result[name] = values[name] === "" ? null : Number(values[name])
  return result
}

export function refreshSpools(cache: ReturnType<typeof useQueryClient>) {
  return invalidate(cache, [
    allOf(spoolInventoryReadLocalSpoolsQueryKey),
    spoolInventoryReadSpoolsQueryKey(),
  ])
}

/** Add or edit a spool of the local inventory; empty fields use the profile. */
export function LocalSpoolDialog({
  spool,
  onClose,
}: {
  spool: LocalSpoolPublic | null
  onClose: () => void
}) {
  const cache = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const profiles = useFilamentProfiles()
  const local = (profiles.data?.profiles ?? []).filter((item) => !item.provider)
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: toForm(spool),
  })
  const profile = local.find((item) => item.id === form.watch("profile_id"))
  // Inherited values shown as placeholders (from the selected profile).
  const inherited: Partial<Record<keyof Values, string>> = profile
    ? {
        name: profile.name,
        vendor: profile.manufacturer ?? "",
        material: profile.material,
        color_hex: profile.color_hex ?? "",
        initial_weight: profile.filament_weight_g?.toString() ?? "",
        remaining_weight: spool
          ? ""
          : (profile.filament_weight_g?.toString() ?? ""),
        spool_weight: profile.spool_weight_g?.toString() ?? "",
        diameter_mm: profile.diameter_mm?.toString() ?? "",
        density: profile.density?.toString() ?? "",
      }
    : {}
  const save = useMutation({
    mutationFn: (values: Values) =>
      spool
        ? SpoolInventoryService.inventoryUpdateLocalSpool({
            path: { spool_id: spool.id },
            body: fromForm(values),
          })
        : SpoolInventoryService.inventoryCreateLocalSpool({
            body: fromForm(values),
          }),
    onSuccess: () => {
      showSuccessToast(spool ? "Spool saved" : "Spool added")
      void refreshSpools(cache)
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const remove = useMutation({
    mutationFn: async () => {
      if (!spool) return false
      const ok = await confirm({
        title: `Delete spool #${spool.id}?`,
        description:
          "Its tag assignments and threshold are removed too. Printer tools and past prints keep the number. Archive the spool instead to keep it.",
        confirmLabel: "Delete",
        destructive: true,
      })
      if (!ok) return false
      await SpoolInventoryService.inventoryDeleteLocalSpool({
        path: { spool_id: spool.id },
      })
      return true
    },
    onSuccess: (deleted) => {
      if (!deleted) return
      showSuccessToast("Spool deleted")
      void refreshSpools(cache)
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  const busy = save.isPending || remove.isPending
  const field = (
    name: (typeof TEXT)[number] | (typeof NUMBERS)[number],
    label: string,
    extra: { type?: string; step?: string; description?: string } = {},
  ) => (
    <TextField
      form={form}
      name={name}
      label={label}
      type="text"
      inputMode={extra.type === "number" ? "decimal" : undefined}
      placeholder={inherited[name] || undefined}
      description={extra.description}
    />
  )
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose()
      }}
    >
      <DialogContent
        className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl"
        showCloseButton={!busy}
      >
        <DialogHeader>
          <DialogTitle>
            {spool ? `Edit spool #${spool.id}` : "Add spool"}
          </DialogTitle>
          <DialogDescription>
            Empty fields use the filament profile (shown greyed out), so profile
            changes reach the spool.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={form.handleSubmit((values) => save.mutate(values))}
        >
          <div className="space-y-2">
            <Label htmlFor="local-spool-profile">Filament profile</Label>
            <Controller
              control={form.control}
              name="profile_id"
              render={({ field: control }) => (
                <SearchableSelect
                  id="local-spool-profile"
                  value={control.value}
                  onValueChange={control.onChange}
                  disabled={!profiles.data}
                  options={[
                    { value: "", label: "No profile" },
                    ...local.map((item) => ({
                      value: item.id,
                      label: item.name,
                      description: [item.material, item.manufacturer]
                        .filter(Boolean)
                        .join(" · "),
                      icon: <Swatch hex={item.color_hex ?? null} />,
                    })),
                  ]}
                  placeholder="No profile"
                  searchPlaceholder="Search profiles…"
                  emptyMessage="No matching profile."
                />
              )}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {field("name", "Name")}
            {field("vendor", "Vendor")}
            {field("material", "Material")}
            {field("color_hex", "Color (hex)")}
            {field("remaining_weight", "Remaining (g)", {
              type: "number",
              description: spool ? undefined : "Empty: a full spool.",
            })}
            {field("initial_weight", "Net weight when new (g)", {
              type: "number",
            })}
            {field("spool_weight", "Empty spool (g)", {
              type: "number",
              description: "Needed to weigh the spool.",
            })}
            {field("location", "Location")}
            {field("price", "Price of the spool", {
              type: "number",
              description: "Prices its filament in print costs.",
            })}
            {field("diameter_mm", "Diameter (mm)", { type: "number" })}
            {field("density", "Density (g/cm³)", {
              type: "number",
              description: "Needed to book lengths as weight.",
            })}
            <div className="space-y-2">
              <Label htmlFor="local-spool-status">Status</Label>
              <NativeSelect
                id="local-spool-status"
                {...form.register("status")}
              >
                {SPOOL_STATUS_KEYS.map((key) => (
                  <option key={key} value={key}>
                    {SPOOL_STATUS_LABELS[key]}
                  </option>
                ))}
              </NativeSelect>
              <p className="text-sm text-muted-foreground">
                A booked print sets new/opened/drying to active, 0 g to empty.
              </p>
            </div>
          </div>
          <TextField
            form={form}
            name="notes"
            label="Notes"
            multiline
            rows={2}
          />
          <DialogFooter className="gap-2">
            {spool && (
              <LoadingButton
                type="button"
                variant="destructive"
                className="sm:mr-auto"
                loading={remove.isPending}
                disabled={busy}
                onClick={() => remove.mutate()}
              >
                Delete
              </LoadingButton>
            )}
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={save.isPending}
              disabled={busy}
            >
              {spool ? "Save" : "Add spool"}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
