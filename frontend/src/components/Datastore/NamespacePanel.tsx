import { Plus, Trash2 } from "lucide-react"
import { useState } from "react"
import { EmptyState } from "@/components/Common/EmptyState"
import { JsonEditor } from "@/components/Common/JsonEditor"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { getErrorMessage } from "@/utils"
import { type Datastore, validName } from "./useDatastore"

/**
 * Keys and the value editor of the selected namespace. Keyed by namespace in
 * the parent, so the key filter resets when switching.
 */
export function NamespacePanel({
  store,
  namespace,
}: {
  store: Datastore
  namespace: string
}) {
  const [filter, setFilter] = useState("")
  const { entries, selectedKey, busy, save } = store
  const keys = Object.keys(entries.data ?? {})
  return (
    <section className={cardVariants({ className: "min-w-0 space-y-4 p-4" })}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="break-all font-semibold">{namespace}</h2>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            disabled={busy || keys.length === 0}
            onClick={() => void store.clearValues()}
          >
            Clear values
          </Button>
          <Button
            variant="destructive"
            disabled={busy}
            onClick={() => void store.removeNamespace()}
          >
            <Trash2 className="size-4" />
            Delete namespace
          </Button>
        </div>
      </div>
      <QueryState
        pending={entries.isPending}
        error={entries.isError}
        loadingMessage="Loading values…"
        errorMessage="Unable to load values."
        onRetry={() => void entries.refetch()}
      />
      {entries.isSuccess && (
        <div className="grid gap-6 xl:grid-cols-[220px_minmax(0,1fr)]">
          <div className="space-y-3">
            <Button
              variant="outline"
              className="w-full"
              disabled={busy}
              onClick={() => void store.newValue()}
            >
              <Plus className="size-4" />
              New value
            </Button>
            <Input
              aria-label="Filter keys"
              placeholder="Filter keys…"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
            />
            <fieldset
              className="flex max-h-96 flex-col gap-1 overflow-auto"
              aria-label="Keys"
            >
              {keys
                .filter((key) =>
                  key.toLowerCase().includes(filter.toLowerCase()),
                )
                .sort()
                .map((key) => (
                  <Button
                    key={key}
                    variant={selectedKey === key ? "secondary" : "ghost"}
                    className="justify-start"
                    disabled={busy}
                    aria-pressed={selectedKey === key}
                    onClick={() => void store.selectKey(key)}
                  >
                    <span className="truncate" title={key}>
                      {key}
                    </span>
                  </Button>
                ))}
            </fieldset>
            {keys.length === 0 && (
              <EmptyState
                compact
                title="This namespace is empty."
                description="Add a key and value with the form."
              />
            )}
          </div>
          <form
            className="min-w-0 space-y-4"
            onSubmit={(event) => {
              event.preventDefault()
              void store.saveValue()
            }}
          >
            <div className="space-y-2">
              <Label htmlFor="datastore-key">Key</Label>
              <Input
                id="datastore-key"
                value={store.keyName}
                // The key of a saved value cannot change.
                disabled={busy || selectedKey !== null}
                maxLength={255}
                onChange={(event) => store.editKey(event.target.value)}
                placeholder="settings"
              />
            </div>
            <JsonEditor
              id="datastore-value"
              label="Value (JSON)"
              value={store.value}
              disabled={busy}
              className="min-h-72"
              onChange={(event) => store.editValue(event.target.value)}
              help="Objects, arrays, strings, numbers, booleans and null are supported."
            />
            {(store.validation || save.isError) && (
              <ErrorNotice>
                {store.validation || getErrorMessage(save.error)}
              </ErrorNotice>
            )}
            <div className="flex flex-wrap gap-2">
              <LoadingButton
                type="submit"
                loading={save.isPending}
                disabled={busy || !validName(store.keyName)}
              >
                Save value
              </LoadingButton>
              {selectedKey !== null && (
                <Button
                  type="button"
                  variant="destructive"
                  disabled={busy}
                  onClick={() => void store.deleteValue()}
                >
                  Delete value
                </Button>
              )}
            </div>
          </form>
        </div>
      )}
    </section>
  )
}
