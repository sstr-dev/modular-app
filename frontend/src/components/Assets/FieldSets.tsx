import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { AssetsService } from "@/client"
import { assetsGetFieldSetOptions } from "@/client/@tanstack/react-query.gen"
import { QueryState } from "@/components/Common/QueryState"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import {
  type FieldDefinition,
  type FieldSetEntity,
  useAssetMutation,
} from "./common"
import {
  cleanDefinitions,
  FieldDefinitionsEditor,
} from "./FieldDefinitionsEditor"

const entities: Record<FieldSetEntity, string> = {
  company: "Companies",
  person: "People",
  location: "Locations",
  license: "Licenses",
  consumable_item: "Consumables",
  contract: "Contracts",
  service: "Services",
}

function Editor({
  entity,
  saved,
}: {
  entity: FieldSetEntity
  saved: FieldDefinition[]
}) {
  // Seeded once per entity (the editor is keyed); refetches do not reset edits.
  const [fields, setFields] = useState(saved)
  const dirty = JSON.stringify(fields) !== JSON.stringify(saved)
  useUnsavedChanges(dirty, "custom fields")
  const save = useAssetMutation(
    () =>
      AssetsService.updateFieldSet({
        path: { entity },
        body: { field_definitions: cleanDefinitions(fields) },
      }),
    "Custom fields saved",
    (response) => setFields(response.data.field_definitions),
  )
  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate(undefined)
      }}
    >
      <FieldDefinitionsEditor value={fields} onChange={setFields} />
      <LoadingButton type="submit" loading={save.isPending} disabled={!dirty}>
        Save custom fields
      </LoadingButton>
    </form>
  )
}

/** Custom fields of companies, people and locations (asset types have their own). */
export function FieldSetsPanel() {
  const [entity, setEntity] = useState<FieldSetEntity>("company")
  const fieldSet = useQuery(assetsGetFieldSetOptions({ path: { entity } }))
  return (
    <div className="max-w-3xl space-y-4">
      <p className="text-sm text-muted-foreground">
        Extra details for master data, e.g. a VAT id for companies or a cost
        center for people. Custom fields of assets are defined per asset type.
      </p>
      <div className="max-w-xs space-y-1">
        <Label htmlFor="field-set-entity">Fields for</Label>
        <NativeSelect
          id="field-set-entity"
          value={entity}
          onChange={(event) => setEntity(event.target.value as FieldSetEntity)}
        >
          {Object.entries(entities).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </NativeSelect>
      </div>
      <QueryState
        pending={fieldSet.isPending}
        error={fieldSet.isError}
        loadingMessage="Loading custom fields…"
        errorMessage="Could not load custom fields."
        onRetry={() => void fieldSet.refetch()}
      />
      {fieldSet.data && (
        <Editor
          key={entity}
          entity={entity}
          saved={fieldSet.data.field_definitions}
        />
      )}
    </div>
  )
}
