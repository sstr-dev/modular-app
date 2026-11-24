import { useQuery } from "@tanstack/react-query"
import { FileUp } from "lucide-react"
import { useMemo, useState } from "react"
import {
  type AssetImportInspection,
  type AssetImportOptions_Output,
  type AssetImportResult,
  AssetsService,
} from "@/client"
import { assetsListImportProfilesOptions } from "@/client/@tanstack/react-query.gen"
import { MultiSearchableSelect } from "@/components/Common/MultiSearchableSelect"
import { ErrorNotice, WarningNotice } from "@/components/Common/Notice"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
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
import { NativeSelect } from "@/components/ui/native-select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import { statusLabels, useAssetLookups, useAssetMutation } from "./common"

type Options = AssetImportOptions_Output

const defaults: Options = {
  match_on: ["asset_tag", "serial_number"],
  on_duplicate: "update",
  create_missing: true,
  default_status: "in_stock",
  sheet: null,
}

const IGNORE = ""

/**
 * Import assets from CSV, .xlsx, YAML or JSON (file or pasted text): choose a
 * type and source, map the
 * columns (guessed from the headers or taken from a saved profile), check
 * with a dry run, then import.
 */
export function ImportDialog({ onClose }: { onClose: () => void }) {
  const { types } = useAssetLookups()
  const profiles = useQuery(assetsListImportProfilesOptions())
  const [typeId, setTypeId] = useState("")
  const [profileId, setProfileId] = useState("")
  const [chosen, setChosen] = useState<File | null>(null)
  const [source, setSource] = useState<"file" | "paste">("file")
  const [pasteFormat, setPasteFormat] = useState<"csv" | "yaml" | "json">("csv")
  const [pasted, setPasted] = useState("")
  // Pasted text travels as a small file, so mapping, dry run and profiles
  // work the same for both sources.
  const file = useMemo(
    () =>
      source === "file"
        ? chosen
        : pasted.trim()
          ? new File([pasted], `pasted.${pasteFormat}`, { type: "text/plain" })
          : null,
    [source, chosen, pasted, pasteFormat],
  )
  const [inspection, setInspection] = useState<AssetImportInspection | null>(
    null,
  )
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [options, setOptions] = useState<Options>(defaults)
  const [result, setResult] = useState<AssetImportResult | null>(null)
  const [profileName, setProfileName] = useState("")

  const inspect = useAssetMutation(
    async (sheet: string | null) =>
      (
        await AssetsService.inspectImport({
          body: {
            file: file as File,
            type_id: typeId || undefined,
            sheet: sheet ?? undefined,
          },
        })
      ).data,
    "File read",
    (found) => {
      setInspection(found)
      setResult(null)
      setOptions((current) => ({ ...current, sheet: found.sheet }))
      const profile = profiles.data?.data.find((item) => item.id === profileId)
      // A profile's mapping wins for columns the file has; else the guess.
      setMapping(
        profile
          ? Object.fromEntries(
              Object.entries(profile.mapping).filter(([column]) =>
                found.columns.includes(column),
              ),
            )
          : found.suggested,
      )
    },
  )
  const run = useAssetMutation(
    async (dryRun: boolean) =>
      (
        await AssetsService.runImport({
          body: {
            file: file as File,
            settings: JSON.stringify({
              ...options,
              type_id: typeId,
              mapping,
              dry_run: dryRun,
              profile_id: profileId || null,
            }),
          },
        })
      ).data,
    "Done",
    setResult,
  )
  const saveProfile = useAssetMutation(async () => {
    const body = {
      name: profileName.trim(),
      type_id: typeId || null,
      mapping,
      options,
    }
    const existing = profiles.data?.data.find(
      (item) => item.name.toLowerCase() === body.name.toLowerCase(),
    )
    return existing
      ? AssetsService.updateImportProfile({
          path: { profile_id: existing.id },
          body,
        })
      : AssetsService.createImportProfile({ body })
  }, "Import profile saved")

  const fields = inspection?.fields ?? []
  const matchOptions = [
    { value: "asset_tag", label: "Asset tag" },
    { value: "serial_number", label: "Serial number" },
    { value: "hostname", label: "Hostname" },
    ...fields
      .filter((field) => field.key.startsWith("extra."))
      .map((field) => ({ value: field.key, label: field.label })),
  ]
  const mappedName = Object.values(mapping).includes("name")
  const busy = inspect.isPending || run.isPending

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose()
      }}
    >
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>Import assets</DialogTitle>
          <DialogDescription>
            CSV, Excel (.xlsx), YAML or JSON (file or pasted), up to 5 MiB and
            5000 rows. Check the result with a dry run before importing.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-4 sm:grid-cols-3">
          <div className="space-y-2">
            <Label htmlFor="import-type">Asset type</Label>
            <NativeSelect
              id="import-type"
              value={typeId}
              onChange={(event) => {
                setTypeId(event.target.value)
                setInspection(null)
              }}
            >
              <option value="">Choose a type…</option>
              {(types.data?.data ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="space-y-2">
            <Label htmlFor="import-profile">Profile (optional)</Label>
            <NativeSelect
              id="import-profile"
              value={profileId}
              onChange={(event) => {
                const id = event.target.value
                setProfileId(id)
                const profile = profiles.data?.data.find(
                  (item) => item.id === id,
                )
                if (profile) {
                  if (profile.type_id) setTypeId(profile.type_id)
                  setOptions(profile.options)
                  setProfileName(profile.name)
                  setInspection(null)
                }
              }}
            >
              <option value="">No profile</option>
              {(profiles.data?.data ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="space-y-2">
            <Label htmlFor="import-source">Source</Label>
            <NativeSelect
              id="import-source"
              value={source}
              onChange={(event) => {
                setSource(event.target.value as "file" | "paste")
                setInspection(null)
              }}
            >
              <option value="file">File</option>
              <option value="paste">Paste text</option>
            </NativeSelect>
          </div>
          {source === "file" ? (
            <div className="space-y-2">
              <Label htmlFor="import-file">File</Label>
              <Input
                id="import-file"
                type="file"
                accept=".csv,.xlsx,.yaml,.yml,.json,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                onChange={(event) => {
                  setChosen(event.target.files?.[0] ?? null)
                  setInspection(null)
                }}
              />
            </div>
          ) : (
            <div className="space-y-2">
              <Label htmlFor="import-format">Format</Label>
              <NativeSelect
                id="import-format"
                value={pasteFormat}
                onChange={(event) => {
                  setPasteFormat(event.target.value as "csv" | "yaml" | "json")
                  setInspection(null)
                }}
              >
                <option value="csv">CSV</option>
                <option value="yaml">YAML</option>
                <option value="json">JSON</option>
              </NativeSelect>
            </div>
          )}
        </div>
        {source === "paste" && (
          <div className="space-y-2">
            <Label htmlFor="import-text">Text</Label>
            <Textarea
              id="import-text"
              className="max-h-[40vh] min-h-40 overflow-y-auto font-mono text-xs [field-sizing:fixed]"
              spellCheck={false}
              value={pasted}
              placeholder={
                pasteFormat === "csv"
                  ? "Name;Serial number;Location\nDoor sensor;SN-1;House / Hall"
                  : pasteFormat === "yaml"
                    ? "- Name: Door sensor\n  Serial number: SN-1\n  Location: House / Hall"
                    : '[{"Name": "Door sensor", "Location": "House / Hall"}]'
              }
              onChange={(event) => {
                setPasted(event.target.value)
                setInspection(null)
              }}
            />
            <p className="text-xs text-muted-foreground">
              First line (CSV) or keys (YAML/JSON) are the column names; they
              are mapped to fields in the next step.
            </p>
          </div>
        )}
        <LoadingButton
          variant="outline"
          className="self-start"
          disabled={!typeId || !file}
          loading={inspect.isPending}
          onClick={() => inspect.mutate(options.sheet ?? null)}
        >
          <FileUp /> {source === "file" ? "Read file" : "Read text"}
        </LoadingButton>

        {inspection && (
          <>
            {inspection.sheets.length > 1 && (
              <div className="max-w-xs space-y-2">
                <Label htmlFor="import-sheet">Sheet</Label>
                <NativeSelect
                  id="import-sheet"
                  value={inspection.sheet ?? ""}
                  onChange={(event) => inspect.mutate(event.target.value)}
                >
                  {inspection.sheets.map((sheet) => (
                    <option key={sheet} value={sheet}>
                      {sheet}
                    </option>
                  ))}
                </NativeSelect>
              </div>
            )}
            <p className="text-sm text-muted-foreground">
              {inspection.row_count} rows in {inspection.filename}. Choose the
              field for each column; unassigned columns are ignored. Paths like
              “House / Office” create nested locations.
            </p>
            <div className="max-h-80 overflow-auto rounded-md border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Column</TableHead>
                    <TableHead>Examples</TableHead>
                    <TableHead>Field</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {inspection.columns.map((column, index) => (
                    <TableRow key={column}>
                      <TableCell className="font-medium">{column}</TableCell>
                      <TableCell className="max-w-56 truncate text-muted-foreground">
                        {inspection.sample
                          .map((row) => row[index])
                          .filter(Boolean)
                          .slice(0, 3)
                          .join(" · ")}
                      </TableCell>
                      <TableCell>
                        <NativeSelect
                          aria-label={`Field for ${column}`}
                          value={mapping[column] ?? IGNORE}
                          onChange={(event) => {
                            const next = { ...mapping }
                            if (event.target.value === IGNORE)
                              delete next[column]
                            else next[column] = event.target.value
                            setMapping(next)
                          }}
                        >
                          <option value={IGNORE}>— ignore —</option>
                          {fields.map((field) => (
                            <option
                              key={field.key}
                              value={field.key}
                              disabled={
                                Object.values(mapping).includes(field.key) &&
                                mapping[column] !== field.key
                              }
                            >
                              {field.label}
                              {field.key.startsWith("extra.")
                                ? " (custom)"
                                : ""}
                              {field.required ? " *" : ""}
                            </option>
                          ))}
                        </NativeSelect>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="import-match">Find existing assets by</Label>
                <MultiSearchableSelect
                  id="import-match"
                  values={options.match_on}
                  onValuesChange={(values) =>
                    setOptions({ ...options, match_on: values.slice(0, 5) })
                  }
                  options={matchOptions}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="import-duplicate">When an asset exists</Label>
                <NativeSelect
                  id="import-duplicate"
                  value={options.on_duplicate}
                  onChange={(event) =>
                    setOptions({
                      ...options,
                      on_duplicate: event.target.value as "update" | "skip",
                    })
                  }
                >
                  <option value="update">Update it</option>
                  <option value="skip">Skip the row</option>
                </NativeSelect>
              </div>
              <div className="space-y-2">
                <Label htmlFor="import-status">Status of new assets</Label>
                <NativeSelect
                  id="import-status"
                  value={options.default_status}
                  onChange={(event) =>
                    setOptions({
                      ...options,
                      default_status: event.target
                        .value as Options["default_status"],
                    })
                  }
                >
                  {Object.entries(statusLabels).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </NativeSelect>
              </div>
              <div className="flex items-start gap-2 self-end pb-2">
                <Checkbox
                  id="import-create"
                  checked={options.create_missing}
                  onCheckedChange={(checked) =>
                    setOptions({ ...options, create_missing: checked === true })
                  }
                />
                <Label htmlFor="import-create" className="font-normal">
                  Create missing locations, models, companies and people
                </Label>
              </div>
            </div>

            <div className="flex flex-wrap items-end gap-2">
              <div className="space-y-2">
                <Label htmlFor="import-profile-name">Save as profile</Label>
                <Input
                  id="import-profile-name"
                  value={profileName}
                  maxLength={128}
                  placeholder="e.g. IoT list"
                  onChange={(event) => setProfileName(event.target.value)}
                />
              </div>
              <LoadingButton
                variant="outline"
                disabled={!profileName.trim()}
                loading={saveProfile.isPending}
                onClick={() => saveProfile.mutate(undefined)}
              >
                Save profile
              </LoadingButton>
            </div>

            {!mappedName && (
              <WarningNotice>Assign a column to “Name”.</WarningNotice>
            )}
            {result && (
              <div
                className="space-y-2 rounded-md border p-3 text-sm"
                role="status"
              >
                <p className="font-medium">
                  {result.dry_run ? "Dry run: " : "Imported: "}
                  {result.created_count} new, {result.updated_count} updated,{" "}
                  {result.skipped_count} skipped, {result.error_count} errors of{" "}
                  {result.total_rows} rows
                </p>
                {result.errors.length > 0 && (
                  <ErrorNotice title="Rows with errors (not imported)">
                    <ul className="max-h-40 list-disc overflow-auto pl-5">
                      {result.errors.map((error) => (
                        <li key={`${error.row}-${error.message}`}>
                          Row {error.row}: {error.message}
                        </li>
                      ))}
                    </ul>
                  </ErrorNotice>
                )}
              </div>
            )}
          </>
        )}

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={onClose}
          >
            {result && !result.dry_run ? "Close" : "Cancel"}
          </Button>
          {inspection && (
            <>
              <LoadingButton
                variant="outline"
                disabled={!mappedName || busy}
                loading={run.isPending && run.variables === true}
                onClick={() => run.mutate(true)}
              >
                Dry run
              </LoadingButton>
              <LoadingButton
                disabled={!mappedName || !result?.dry_run || busy}
                loading={run.isPending && run.variables === false}
                onClick={() => run.mutate(false)}
              >
                Import
              </LoadingButton>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
