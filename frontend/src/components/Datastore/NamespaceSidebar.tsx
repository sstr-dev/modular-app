import { Plus } from "lucide-react"
import { useId, useState } from "react"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { type Datastore, validName } from "./useDatastore"

/** Create a namespace and pick the one to edit. */
export function NamespaceSidebar({ store }: { store: Datastore }) {
  const id = useId()
  const [name, setName] = useState("")
  const { namespaces, namespace, busy } = store
  return (
    <aside className={cardVariants({ className: "space-y-4 p-4" })}>
      <h2 className="font-semibold">Namespaces</h2>
      <form
        className="space-y-2"
        onSubmit={async (event) => {
          event.preventDefault()
          if (await store.createNamespace(name)) setName("")
        }}
      >
        <Label htmlFor={id}>New namespace</Label>
        <Input
          id={id}
          maxLength={255}
          value={name}
          disabled={busy}
          onChange={(event) => setName(event.target.value)}
          placeholder="plugin.settings"
        />
        <Button
          type="submit"
          variant="outline"
          className="w-full"
          disabled={busy || !validName(name)}
        >
          <Plus className="size-4" />
          Create namespace
        </Button>
      </form>
      <QueryState
        pending={namespaces.isPending}
        error={namespaces.isError}
        loadingMessage="Loading namespaces…"
        errorMessage="Unable to load namespaces."
        onRetry={() => void namespaces.refetch()}
      />
      {namespaces.data?.length === 0 && (
        <EmptyState
          compact
          title="No namespaces yet"
          description="Create one to get started."
        />
      )}
      <nav
        aria-label="Namespaces"
        className="flex max-h-96 flex-col gap-1 overflow-auto"
      >
        {namespaces.data?.map((item) => (
          <Button
            key={item}
            variant={namespace === item ? "secondary" : "ghost"}
            className="justify-start"
            disabled={busy}
            aria-pressed={namespace === item}
            onClick={() => void store.selectNamespace(item)}
          >
            <span className="truncate" title={item}>
              {item}
            </span>
          </Button>
        ))}
      </nav>
    </aside>
  )
}
