import { useMutation, useQuery } from "@tanstack/react-query"
import { AxiosError } from "axios"
import { useId, useState } from "react"
import { client } from "@/client/client.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

type Instance = {
  id: string
  plugin: string
  config?: Record<string, unknown>
  enabled?: boolean
  [key: string]: unknown
}
type Configuration = { instances?: Instance[]; [key: string]: unknown }
type Agent = {
  id: string
  config_revision: number
  configuration: Configuration
}
type Printer = {
  id: string
  name: string
  provider: string
  provider_variant: string | null
  group: string | null
}

async function request<T>(
  url: string,
  method: "GET" | "PUT" = "GET",
  body?: unknown,
) {
  return (
    await client.request<{ 200: T }, unknown, true>({
      url,
      method,
      body,
      throwOnError: true,
      responseType: "json",
      security: [{ scheme: "bearer", type: "http" }],
      headers: body ? { "Content-Type": "application/json" } : undefined,
    })
  ).data
}

const printerId = (instance: Instance) =>
  typeof instance.config?.printer_id === "string"
    ? instance.config.printer_id
    : undefined
const assignedIds = (configuration: Configuration) =>
  new Set(
    (configuration.instances ?? []).flatMap((instance) => {
      const id = printerId(instance)
      return id ? [id] : []
    }),
  )

export function PrinterAssignments({
  agent,
  refresh,
}: {
  agent: Agent
  refresh: () => Promise<void>
}) {
  const id = useId()
  const { user } = useAuth()
  const { showSuccessToast } = useCustomToast()
  const [base, setBase] = useState(agent)
  const [selected, setSelected] = useState(() =>
    assignedIds(agent.configuration),
  )
  const [search, setSearch] = useState("")
  const [error, setError] = useState("")
  const [conflict, setConflict] = useState(false)
  const [reloadOpen, setReloadOpen] = useState(false)
  const stale = conflict || base.config_revision !== agent.config_revision
  const inventory = useQuery({
    queryKey: ["printers", user?.id, "assignment-inventory"],
    enabled: !!user?.is_superuser,
    queryFn: async () => {
      const printers: Printer[] = []
      let count = 0
      do {
        const page = await request<{ data: Printer[]; count: number }>(
          `/api/v1/printers/?skip=${printers.length}&limit=100`,
        )
        if (!page.data.length) break
        printers.push(...page.data)
        count = page.count
      } while (printers.length < count)
      return printers
    },
  })
  const save = useMutation({
    mutationFn: async () => {
      const existing = base.configuration.instances ?? []
      const retained = existing.filter((instance) => {
        const id = printerId(instance)
        return !id || selected.has(id)
      })
      const previous = assignedIds(base.configuration)
      const added = [...selected]
        .filter((id) => !previous.has(id))
        .map((id) => {
          const printer = inventory.data?.find((printer) => printer.id === id)
          if (!printer)
            throw new Error(
              "Printer no longer available. Reload the inventory.",
            )
          return {
            id: crypto.randomUUID(),
            name: printer.name,
            plugin: printer.provider,
            enabled: true,
            config: { printer_id: id },
            allowed_actions: [],
          }
        })
      return request<Agent>(`/api/v1/agents/${agent.id}/config`, "PUT", {
        revision: base.config_revision,
        configuration: {
          ...base.configuration,
          instances: [...retained, ...added],
        },
      })
    },
    onSuccess: (updated) => {
      setBase(updated)
      setSelected(assignedIds(updated.configuration))
      setError("")
      setConflict(false)
      showSuccessToast("Printer assignments saved")
      void refresh()
    },
    onError: (error) => {
      if (error instanceof AxiosError && error.response?.status === 409) {
        setConflict(true)
        setError(
          "Configuration changed. Reload before saving; your selection is preserved.",
        )
        void refresh()
      } else handleError.call(setError, error)
    },
  })
  const reload = useMutation({
    mutationFn: () => request<Agent>(`/api/v1/agents/${agent.id}`),
    onSuccess: (latest) => {
      setBase(latest)
      setSelected(assignedIds(latest.configuration))
      setConflict(false)
      setError("")
      setReloadOpen(false)
      void refresh()
    },
    onError: handleError.bind(setError),
  })
  const visible =
    inventory.data?.filter((printer) =>
      `${printer.name} ${printer.group ?? ""} ${printer.provider} ${printer.provider_variant ?? "default"}`
        .toLowerCase()
        .includes(search.toLowerCase()),
    ) ?? []
  const busy = save.isPending || reload.isPending
  const change = (ids: string[], checked: boolean) =>
    setSelected((current) => {
      const next = new Set(current)
      for (const id of ids) {
        if (checked) next.add(id)
        else next.delete(id)
      }
      return next
    })
  return (
    <section
      className="space-y-3 rounded-md border p-3"
      aria-label="Printer assignments"
    >
      <h3 className="font-medium">Assigned printers</h3>
      <p className="text-sm text-muted-foreground">
        Select multiple printers for this agent. Each printer runs in its own
        module instance.
      </p>
      <QueryState
        pending={inventory.isPending}
        error={inventory.isError}
        loadingMessage="Loading printers…"
        errorMessage="Unable to load printers."
        onRetry={() => void inventory.refetch()}
      />
      <Label htmlFor={`${id}-search`}>Search printers</Label>
      <Input
        id={`${id}-search`}
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        placeholder="Name, group, provider or variant"
      />
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline">{selected.size} selected</Badge>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={busy || !visible.length}
          onClick={() =>
            change(
              visible.map((printer) => printer.id),
              true,
            )
          }
        >
          Select all shown
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={busy || !visible.length}
          onClick={() =>
            change(
              visible.map((printer) => printer.id),
              false,
            )
          }
        >
          Deselect all shown
        </Button>
      </div>
      <div className="max-h-64 space-y-2 overflow-y-auto">
        {visible.map((printer) => (
          <div
            key={printer.id}
            className="flex items-center gap-3 rounded-md border p-2"
          >
            <Checkbox
              id={`${id}-${printer.id}`}
              checked={selected.has(printer.id)}
              disabled={busy}
              onCheckedChange={(checked) =>
                change([printer.id], checked === true)
              }
            />
            <Label
              htmlFor={`${id}-${printer.id}`}
              className="flex-1 flex-col items-start gap-1"
            >
              <span>{printer.name}</span>
              <span className="text-xs text-muted-foreground">
                {printer.provider} · {printer.provider_variant || "default"}
                {printer.group ? ` · ${printer.group}` : ""}
              </span>
            </Label>
            {base.configuration.instances?.some(
              (instance) =>
                printerId(instance) === printer.id &&
                instance.enabled === false,
            ) && <Badge variant="outline">Disabled instance</Badge>}
          </div>
        ))}
        {inventory.isSuccess && !visible.length && (
          <p className="text-sm text-muted-foreground">No matching printers.</p>
        )}
      </div>
      {stale && (
        <p role="alert" className="text-sm text-destructive">
          Configuration changed. Reload before saving; your selection is
          preserved.
        </p>
      )}
      {error && !stale && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <LoadingButton
          type="button"
          loading={save.isPending}
          disabled={stale || busy || !inventory.isSuccess || inventory.isError}
          onClick={() => save.mutate()}
        >
          Save printer assignments
        </LoadingButton>
        <Button
          type="button"
          variant="outline"
          disabled={busy}
          onClick={() => setReloadOpen(true)}
        >
          Reload assignments
        </Button>
      </div>
      <ConfirmDialog
        open={reloadOpen}
        onOpenChange={setReloadOpen}
        title="Reload printer assignments?"
        description="Your unsaved selection will be replaced with the current assignments."
        confirmLabel="Discard and reload"
        pending={reload.isPending}
        onConfirm={() => reload.mutate()}
      />
    </section>
  )
}
