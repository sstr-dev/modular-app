import { useMutation, useQuery } from "@tanstack/react-query"
import { AxiosError } from "axios"
import { useId, useState } from "react"
import {
  type AgentConfiguration_Output as AgentConfiguration,
  type AgentPublic,
  AgentsService,
  type PluginInstance_Output as PluginInstance,
  PrintersService,
} from "@/client"
import { printersListPrintersQueryKey } from "@/client/@tanstack/react-query.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { ErrorNotice, WarningNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { fetchAllPages } from "@/lib/pagination"
import { handleError } from "@/utils"

type Agent = AgentPublic
type Configuration = AgentConfiguration

const printerId = (instance: PluginInstance) =>
  typeof instance.config?.printer_id === "string"
    ? instance.config.printer_id
    : undefined
/** Actions per assigned printer, from the instance allowlists. */
const assignedActions = (configuration: Configuration) =>
  new Map(
    (configuration.instances ?? []).flatMap((instance) => {
      const id = printerId(instance)
      return id ? [[id, new Set(instance.allowed_actions ?? [])] as const] : []
    }),
  )
const actionLabels: Record<string, string> = {
  info: "Identity",
  history: "Job history",
  pause: "Pause",
  resume: "Resume",
  cancel: "Cancel print",
  print_file: "Send files",
  home: "Home axes",
  temperature: "Set temperatures",
  speed: "Set speed",
}
const knownActions: Record<string, string[]> = {
  moonraker: [
    "moonraker.history",
    "moonraker.pause",
    "moonraker.resume",
    "moonraker.cancel",
    "moonraker.print_file",
    "moonraker.home",
    "moonraker.temperature",
    "moonraker.speed",
  ],
  octoprint: [
    "octoprint.pause",
    "octoprint.resume",
    "octoprint.cancel",
    "octoprint.print_file",
    "octoprint.home",
    "octoprint.temperature",
    "octoprint.speed",
  ],
  prusalink: [
    "prusalink.pause",
    "prusalink.resume",
    "prusalink.cancel",
    "prusalink.print_file",
  ],
}
/** Actions the agent advertises for a provider. */
const advertisedActions = (agent: Agent, provider: string): string[] => {
  const advertised = agent.capabilities?.[provider]
  return Array.isArray(advertised)
    ? advertised.filter((value): value is string => typeof value === "string")
    : []
}
/** Known and advertised actions; known ones may need an agent update. */
const providerActions = (agent: Agent, provider: string): string[] => [
  ...new Set([
    ...(knownActions[provider] ?? []),
    ...advertisedActions(agent, provider),
  ]),
]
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
  const [actions, setActions] = useState(() =>
    assignedActions(agent.configuration),
  )
  const [search, setSearch] = useState("")
  const [error, setError] = useState("")
  const [conflict, setConflict] = useState(false)
  const [reloadOpen, setReloadOpen] = useState(false)
  const stale = conflict || base.config_revision !== agent.config_revision
  const inventory = useQuery({
    // Under the generated list key, so invalidating the printer list refreshes it.
    queryKey: [...printersListPrintersQueryKey(), "all"],
    enabled: !!user?.is_superuser,
    queryFn: ({ signal }) =>
      fetchAllPages(
        async (skip) =>
          (
            await PrintersService.listPrinters({
              query: { skip, limit: 100 },
              signal,
            })
          ).data,
      ),
  })
  const save = useMutation({
    mutationFn: async () => {
      const existing = base.configuration.instances ?? []
      const retained = existing
        .filter((instance) => {
          const id = printerId(instance)
          return !id || selected.has(id)
        })
        .map((instance) => {
          const id = printerId(instance)
          return id
            ? { ...instance, allowed_actions: [...(actions.get(id) ?? [])] }
            : instance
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
            allowed_actions: [...(actions.get(id) ?? [])],
          }
        })
      const { data } = await AgentsService.config({
        path: { agent_id: agent.id },
        body: {
          revision: base.config_revision,
          configuration: {
            ...base.configuration,
            instances: [...retained, ...added],
          },
        },
      })
      return data
    },
    onSuccess: (updated) => {
      setBase(updated)
      setSelected(assignedIds(updated.configuration))
      setActions(assignedActions(updated.configuration))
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
    mutationFn: async () =>
      (await AgentsService.read({ path: { agent_id: agent.id } })).data,
    onSuccess: (latest) => {
      setBase(latest)
      setSelected(assignedIds(latest.configuration))
      setActions(assignedActions(latest.configuration))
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
  const toggleAction = (id: string, action: string, checked: boolean) =>
    setActions((current) => {
      const next = new Map(current)
      const set = new Set(next.get(id))
      if (checked) set.add(action)
      else set.delete(action)
      next.set(id, set)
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
        module instance. Allowed actions control what users may trigger on the
        printer, e.g. loading job history or pausing a print.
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
          <div key={printer.id} className="space-y-2 rounded-md border p-2">
            <div className="flex items-center gap-3">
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
            {selected.has(printer.id) &&
              providerActions(base, printer.provider).length > 0 && (
                <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-2 pl-7 text-sm">
                  <legend className="sr-only">
                    Allowed actions for {printer.name}
                  </legend>
                  <span className="text-xs text-muted-foreground">
                    Allowed actions:
                  </span>
                  {providerActions(base, printer.provider).map((action) => {
                    const short = action.split(".").slice(1).join(".")
                    const checked =
                      actions.get(printer.id)?.has(action) ?? false
                    // The agent rejects configurations with unknown actions.
                    const supported = advertisedActions(
                      base,
                      printer.provider,
                    ).includes(action)
                    return (
                      <div key={action} className="flex items-center gap-2">
                        <Checkbox
                          id={`${id}-${printer.id}-${action}`}
                          checked={checked}
                          disabled={busy || (!supported && !checked)}
                          onCheckedChange={(checked) =>
                            toggleAction(printer.id, action, checked === true)
                          }
                        />
                        <Label
                          htmlFor={`${id}-${printer.id}-${action}`}
                          className="font-normal"
                          title={action}
                        >
                          {actionLabels[short] ?? short}
                          {!supported && (
                            <span className="text-xs text-muted-foreground">
                              (agent update required)
                            </span>
                          )}
                        </Label>
                      </div>
                    )
                  })}
                </fieldset>
              )}
          </div>
        ))}
        {inventory.isSuccess && !visible.length && (
          <p className="text-sm text-muted-foreground">No matching printers.</p>
        )}
      </div>
      {stale && (
        <WarningNotice>
          Configuration changed. Reload before saving; your selection is
          preserved.
        </WarningNotice>
      )}
      {error && !stale && <ErrorNotice>{error}</ErrorNotice>}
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
