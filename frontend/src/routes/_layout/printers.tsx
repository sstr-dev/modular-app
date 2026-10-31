import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { AxiosError } from "axios"
import { Plus, RefreshCw } from "lucide-react"
import { useId, useState } from "react"

import { UsersService } from "@/client"
import { client } from "@/client/client.gen"
import { ConfirmDialog } from "@/components/Common/ConfirmDialog"
import { DataTable, type DataTableColumn } from "@/components/Common/DataTable"
import { DetailPanel } from "@/components/Common/DetailPanel"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { formatTimestamp, handleError } from "@/utils"

type ProviderSettings = {
  url?: string
  websocket?: {
    enabled?: boolean
    url?: string | null
    capture_events?: string[]
    objects?: Record<string, string[] | null> | null
    logging?: {
      send?: boolean
      receive?: boolean
      payload?: boolean
      events?: string[]
      level?: string
    }
  }
}

type Printer = {
  provider_settings?: ProviderSettings
  id: string
  version: number
  name: string
  provider: string
  provider_variant: string | null
  model: string | null
  group: string | null
  notes: string
  detected_name: string | null
  detected_model: string | null
  detected_version: string | null
  detected_at: string | null
  created_at: string
  updated_at: string
}

async function printerApi<T>(
  path: string,
  method: "GET" | "POST" | "PUT" | "DELETE" = "GET",
  body?: unknown,
) {
  const response = await client.request<{ 200: T }, unknown, true>({
    url: `/api/v1/printers${path}`,
    method,
    body,
    throwOnError: true,
    responseType: "json",
    security: [{ scheme: "bearer", type: "http" }],
    headers: body ? { "Content-Type": "application/json" } : undefined,
  })
  return response.data
}

export const Route = createFileRoute("/_layout/printers")({
  staticData: { breadcrumb: "Printers" },
  component: Printers,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [
      { title: `Printers - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` },
    ],
  }),
})

function Printers() {
  const { user } = useAuth()
  const cache = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const [group, setGroup] = useState("")
  const [editor, setEditor] = useState<Printer | "new" | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Printer | null>(null)
  const refresh = () =>
    cache.invalidateQueries({ queryKey: ["printers", user?.id] })
  const listing = useQuery({
    queryKey: ["printers", user?.id, page, group],
    queryFn: () =>
      printerApi<{ data: Printer[]; count: number }>(
        `/?skip=${page * 20}&limit=20${group ? `&group=${encodeURIComponent(group)}` : ""}`,
      ),
    enabled: !!user?.is_superuser,
  })
  const remove = useMutation({
    mutationFn: (id: string) => printerApi(`/${id}`, "DELETE"),
    onSuccess: () => {
      setDeleteTarget(null)
      if (listing.data?.data.length === 1 && page > 0) setPage(page - 1)
      showSuccessToast("Printer deleted")
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const columns: DataTableColumn<Printer>[] = [
    { accessorKey: "name", header: "Printer" },
    { accessorKey: "provider", header: "Provider" },
    { accessorKey: "provider_variant", header: "Variant" },
    { accessorKey: "model", header: "Model" },
    { accessorKey: "group", header: "Group" },
    { accessorKey: "version", header: "Version" },
    {
      id: "actions",
      header: "Actions",
      cell: ({ row }) => (
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setEditor(row.original)}
          >
            Details / Edit
          </Button>
          <Button
            variant="destructive"
            size="sm"
            onClick={() => setDeleteTarget(row.original)}
          >
            Delete
          </Button>
        </div>
      ),
    },
  ]
  if (!user?.is_superuser) return null
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Printers"
        description="Manage printer details and connection settings."
        actions={
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => void refresh()}>
              <RefreshCw />
              Refresh
            </Button>
            <Button onClick={() => setEditor("new")}>
              <Plus />
              New printer
            </Button>
          </div>
        }
      />
      <div className="max-w-sm space-y-2">
        <Label htmlFor="printer-group-filter">Filter by group</Label>
        <Input
          id="printer-group-filter"
          placeholder="All groups"
          value={group}
          onChange={(event) => {
            setGroup(event.target.value)
            setPage(0)
          }}
        />
      </div>
      <QueryState
        pending={listing.isPending}
        error={listing.isError}
        loadingMessage="Loading printers…"
        errorMessage="Unable to load printers."
        onRetry={() => void listing.refetch()}
      />
      {listing.data && (
        <>
          <DataTable
            columns={columns}
            data={listing.data.data}
            manualPagination
            emptyMessage="No printers found."
          />
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm text-muted-foreground">
              {listing.data.count} printers · Page {page + 1}
            </span>
            <div className="flex gap-2">
              <Button
                variant="outline"
                disabled={page === 0 || listing.isFetching}
                onClick={() => setPage(page - 1)}
              >
                Previous
              </Button>
              <Button
                variant="outline"
                disabled={
                  (page + 1) * 20 >= listing.data.count || listing.isFetching
                }
                onClick={() => setPage(page + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </>
      )}
      {editor !== null && (
        <PrinterEditor
          key={editor === "new" ? "new" : `${editor.id}:${editor.version}`}
          printer={editor === "new" ? null : editor}
          onClose={() => setEditor(null)}
          onSaved={() => {
            setEditor(null)
            void refresh()
          }}
          onReload={(printer) => {
            setEditor(printer)
            void refresh()
          }}
        />
      )}
      <ConfirmDialog
        open={!!deleteTarget}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
        title="Delete printer?"
        description={`Permanently delete “${deleteTarget?.name ?? ""}”?`}
        confirmLabel="Delete printer"
        destructive
        pending={remove.isPending}
        onConfirm={() => {
          if (deleteTarget) remove.mutate(deleteTarget.id)
        }}
      />
    </div>
  )
}

function PrinterEditor({
  printer,
  onClose,
  onSaved,
  onReload,
}: {
  printer: Printer | null
  onClose: () => void
  onSaved: () => void
  onReload: (printer: Printer) => void
}) {
  const id = useId()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [fields, setFields] = useState({
    name: printer?.name ?? "",
    provider: printer?.provider ?? "moonraker",
    provider_variant: printer ? (printer.provider_variant ?? "") : "default",
    model: printer?.model ?? "",
    group: printer?.group ?? "",
    notes: printer?.notes ?? "",
  })
  const settings = printer?.provider_settings
  const ws = settings?.websocket
  const [clearApiKey, setClearApiKey] = useState(false)
  const [parameters, setParameters] = useState(
    settings ? JSON.stringify(settings, null, 2) : "",
  )
  const [replaceConnection, setReplaceConnection] = useState(
    !printer || !!settings?.url,
  )
  const [advanced, setAdvanced] = useState(
    !!printer && printer.provider !== "moonraker",
  )
  const [url, setUrl] = useState(settings?.url ?? "")
  const [apiKey, setApiKey] = useState("")
  const [wsEnabled, setWsEnabled] = useState(ws?.enabled ?? true)
  const [wsUrl, setWsUrl] = useState(ws?.url ?? "")
  const [captureEvents, setCaptureEvents] = useState(
    ws?.capture_events?.join(", ") ??
      "notify_status_update, notify_klippy_ready, notify_klippy_shutdown, notify_klippy_disconnected",
  )
  const [logSend, setLogSend] = useState(ws?.logging?.send ?? false)
  const [logReceive, setLogReceive] = useState(ws?.logging?.receive ?? false)
  const [logPayload, setLogPayload] = useState(ws?.logging?.payload ?? false)
  const [logEvents, setLogEvents] = useState(
    ws?.logging?.events?.join(", ") ?? "*",
  )
  const [objects, setObjects] = useState(
    ws?.objects ? JSON.stringify(ws.objects) : "",
  )
  const [error, setError] = useState("")
  const [conflict, setConflict] = useState(false)
  const [reloadOpen, setReloadOpen] = useState(false)
  const save = useMutation({
    mutationFn: (body: unknown) =>
      printerApi<Printer>(
        printer ? `/${printer.id}` : "/",
        printer ? "PUT" : "POST",
        body,
      ),
    gcTime: 0,
    onSuccess: () => {
      showSuccessToast(printer ? "Printer updated" : "Printer created")
      onSaved()
    },
    onError: (err) => {
      if (err instanceof AxiosError && err.response?.status === 409) {
        setConflict(true)
        setError(
          "This printer has changed. Your edits are preserved. Reload the latest version before saving again.",
        )
      } else handleError.call(setError, err)
    },
  })
  const reload = useMutation({
    mutationFn: () => printerApi<Printer>(`/${printer?.id}`),
    onSuccess: (latest) => {
      setReloadOpen(false)
      onReload(latest)
    },
    onError: handleError.bind(showErrorToast),
  })
  const submit = () => {
    setError("")
    let parsed: Record<string, unknown> | undefined
    if (replaceConnection && advanced && parameters.trim()) {
      try {
        parsed = JSON.parse(parameters)
        if (!parsed || Array.isArray(parsed) || typeof parsed !== "object")
          throw new Error()
      } catch {
        setError("Connection parameters must be a JSON object.")
        return
      }
    }
    if (replaceConnection && !advanced) {
      try {
        const parsedUrl = new URL(url)
        if (
          !["http:", "https:"].includes(parsedUrl.protocol) ||
          parsedUrl.username ||
          parsedUrl.password ||
          parsedUrl.search ||
          parsedUrl.hash
        )
          throw new Error()
      } catch {
        setError(
          "Enter an HTTP or HTTPS base URL without credentials, query or fragment.",
        )
        return
      }
      parsed = {
        url: url.trim(),
        ...(clearApiKey
          ? { api_key: null }
          : apiKey
            ? { api_key: apiKey }
            : {}),
      }
      if (fields.provider === "moonraker") {
        const names = (value: string) => [
          ...new Set(value.split(/[\s,]+/).filter(Boolean)),
        ]
        const captured = names(captureEvents)
        const logged = names(logEvents)
        if (
          [captured, logged].some(
            (values) =>
              values.length > 100 ||
              values.some(
                (value) =>
                  value !== "*" && !/^[a-z][a-z0-9_.-]{0,127}$/.test(value),
              ),
          )
        ) {
          setError(
            "Use exact event or method names, separated by commas, or *.",
          )
          return
        }
        let subscriptions: Record<string, string[] | null> | undefined
        try {
          if (wsUrl.trim()) {
            const address = new URL(wsUrl.trim())
            if (
              !["ws:", "wss:"].includes(address.protocol) ||
              address.username ||
              address.password ||
              address.search ||
              address.hash
            )
              throw new Error()
          }
          if (objects.trim()) {
            subscriptions = JSON.parse(objects)
            if (
              !subscriptions ||
              Array.isArray(subscriptions) ||
              typeof subscriptions !== "object" ||
              Object.keys(subscriptions).length > 100 ||
              Object.entries(subscriptions).some(
                ([key, value]) =>
                  !key.trim() ||
                  key.length > 128 ||
                  (value !== null &&
                    (!Array.isArray(value) ||
                      value.length > 100 ||
                      value.some(
                        (field) =>
                          typeof field !== "string" ||
                          !field.trim() ||
                          field.length > 128,
                      ))),
              )
            )
              throw new Error()
          }
        } catch {
          setError(
            "Check the WebSocket URL and object subscriptions: use a ws/wss URL and an object mapping names to null or field lists.",
          )
          return
        }
        parsed.websocket = {
          enabled: wsEnabled,
          url: wsUrl.trim() || null,
          capture_events: captured,
          objects: subscriptions ?? null,
          logging: {
            send: logSend,
            receive: logReceive,
            events: logged,
            payload: logPayload,
          },
        }
      }
    }
    if (replaceConnection && advanced && parsed === undefined) {
      setError("Enter a complete connection parameters object.")
      return
    }
    if (
      printer &&
      (fields.provider !== printer.provider ||
        (fields.provider_variant || null) !== printer.provider_variant) &&
      parsed === undefined
    ) {
      setError(
        "Provide new connection parameters when changing the provider or variant.",
      )
      return
    }
    save.mutate({
      ...fields,
      name: fields.name.trim(),
      provider_variant: fields.provider_variant || null,
      model: fields.model || null,
      group: fields.group || null,
      ...(printer ? { version: printer.version } : {}),
      ...(parsed !== undefined
        ? {
            provider_parms: parsed,
            ...(printer ? { merge_provider_parms: true } : {}),
          }
        : {}),
    })
  }
  return (
    <DetailPanel
      open
      onOpenChange={(open) => {
        if (!open && !save.isPending && !reload.isPending) onClose()
      }}
      title={printer ? "Edit printer" : "New printer"}
      description="Printer details and provider connection configuration."
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          submit()
        }}
      >
        <fieldset
          disabled={save.isPending || reload.isPending}
          className="space-y-4"
        >
          {(
            [
              ["name", "Name", 128],
              ["model", "Model", 256],
              ["group", "Group", 128],
            ] as const
          ).map(([key, label, maxLength]) => (
            <div className="space-y-2" key={key}>
              <Label htmlFor={`${id}-${key}`}>{label}</Label>
              <Input
                id={`${id}-${key}`}
                value={fields[key]}
                maxLength={maxLength}
                required={key === "name"}
                onChange={(event) =>
                  setFields({ ...fields, [key]: event.target.value })
                }
              />
            </div>
          ))}
          <div className="space-y-2">
            <Label htmlFor={`${id}-provider`}>Provider</Label>
            <Select
              value={fields.provider}
              onValueChange={(provider) => {
                setFields({
                  ...fields,
                  provider,
                  provider_variant: provider === "moonraker" ? "default" : "",
                })
                setReplaceConnection(true)
                setAdvanced(provider !== "moonraker")
                setParameters("")
                setUrl("")
                setApiKey("")
              }}
            >
              <SelectTrigger id={`${id}-provider`}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="moonraker">Moonraker / Klipper</SelectItem>
                <SelectItem value="prusalink">
                  PrusaLink (driver planned)
                </SelectItem>
                {!["moonraker", "prusalink"].includes(fields.provider) && (
                  <SelectItem value={fields.provider}>
                    {fields.provider}
                  </SelectItem>
                )}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label htmlFor={`${id}-variant`}>Provider variant</Label>
            {fields.provider === "moonraker" ? (
              <Select
                value={fields.provider_variant || "default"}
                onValueChange={(provider_variant) => {
                  setFields({ ...fields, provider_variant })
                  setReplaceConnection(true)
                }}
              >
                <SelectTrigger id={`${id}-variant`}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="default">Default</SelectItem>
                  <SelectItem value="creality">Creality</SelectItem>
                  <SelectItem value="creality_nexusp">
                    Creality NexusP
                  </SelectItem>
                  {fields.provider_variant &&
                    !["default", "creality", "creality_nexusp"].includes(
                      fields.provider_variant,
                    ) && (
                      <SelectItem value={fields.provider_variant}>
                        {fields.provider_variant}
                      </SelectItem>
                    )}
                </SelectContent>
              </Select>
            ) : (
              <Input
                id={`${id}-variant`}
                value={fields.provider_variant}
                maxLength={128}
                onChange={(event) => {
                  setFields({ ...fields, provider_variant: event.target.value })
                  setReplaceConnection(true)
                }}
              />
            )}
            {fields.provider === "moonraker" &&
              ["creality", "creality_nexusp"].includes(
                fields.provider_variant,
              ) && (
                <p className="text-sm text-muted-foreground">
                  Uses the Moonraker WebSocket, including CFS box data when
                  available. Proprietary legacy Creality and NexusP protocols
                  are not supported.
                </p>
              )}
          </div>
          <div className="space-y-2">
            <Label htmlFor={`${id}-notes`}>Notes</Label>
            <Textarea
              id={`${id}-notes`}
              value={fields.notes}
              maxLength={10000}
              onChange={(event) =>
                setFields({ ...fields, notes: event.target.value })
              }
            />
          </div>
          {printer && (
            <div className="flex items-center gap-2">
              <Checkbox
                id={`${id}-replace`}
                checked={replaceConnection}
                onCheckedChange={(checked) =>
                  setReplaceConnection(checked === true)
                }
              />
              <Label htmlFor={`${id}-replace`}>Edit connection settings</Label>
            </div>
          )}
          {!replaceConnection && (
            <p className="text-sm text-muted-foreground">
              Existing connection settings and credentials will be kept.
            </p>
          )}
          {replaceConnection && (
            <div className="space-y-3">
              {printer && (
                <p className="text-sm text-muted-foreground">
                  Existing credentials are preserved. Enter a new API key to
                  replace it, or select Remove API key.
                </p>
              )}
              <div className="flex items-center gap-2">
                <Checkbox
                  id={`${id}-advanced`}
                  checked={advanced}
                  onCheckedChange={(checked) => setAdvanced(checked === true)}
                />
                <Label htmlFor={`${id}-advanced`}>Use advanced JSON</Label>
              </div>
              {advanced ? (
                <div className="space-y-2">
                  <Label htmlFor={`${id}-parameters`}>
                    Connection parameters (JSON)
                  </Label>
                  <Textarea
                    id={`${id}-parameters`}
                    value={parameters}
                    onChange={(event) => setParameters(event.target.value)}
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <p className="text-sm text-muted-foreground">
                    Enter settings to update. Omitted fields are preserved; use
                    null to clear a value.
                  </p>
                </div>
              ) : (
                <>
                  <div className="space-y-2">
                    <Label htmlFor={`${id}-url`}>Moonraker URL</Label>
                    <Input
                      id={`${id}-url`}
                      type="url"
                      required
                      value={url}
                      onChange={(event) => setUrl(event.target.value)}
                      placeholder="http://printer:7125"
                      autoComplete="off"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor={`${id}-api-key`}>API key</Label>
                    <Input
                      id={`${id}-api-key`}
                      type="password"
                      value={apiKey}
                      onChange={(event) => setApiKey(event.target.value)}
                      autoComplete="new-password"
                      disabled={clearApiKey}
                    />
                    {printer && (
                      <div className="flex items-center gap-2">
                        <Checkbox
                          id={`${id}-clear-key`}
                          checked={clearApiKey}
                          onCheckedChange={(value) =>
                            setClearApiKey(value === true)
                          }
                        />
                        <Label htmlFor={`${id}-clear-key`}>
                          Remove API key
                        </Label>
                      </div>
                    )}
                  </div>
                  {fields.provider === "moonraker" && (
                    <div className="space-y-3 rounded-md border p-3">
                      <h3 className="font-medium">
                        WebSocket and event logging
                      </h3>
                      <div className="flex items-center gap-2">
                        <Checkbox
                          id={`${id}-ws-enabled`}
                          checked={wsEnabled}
                          onCheckedChange={(value) =>
                            setWsEnabled(value === true)
                          }
                        />
                        <Label htmlFor={`${id}-ws-enabled`}>
                          Enable WebSocket
                        </Label>
                      </div>
                      <div className="space-y-2">
                        <Label htmlFor={`${id}-ws-url`}>
                          WebSocket URL (optional)
                        </Label>
                        <Input
                          id={`${id}-ws-url`}
                          type="url"
                          value={wsUrl}
                          onChange={(event) => setWsUrl(event.target.value)}
                          placeholder="Derived from Moonraker URL"
                        />
                      </div>
                      <div className="space-y-2">
                        <Label htmlFor={`${id}-capture`}>Capture events</Label>
                        <Textarea
                          id={`${id}-capture`}
                          value={captureEvents}
                          onChange={(event) =>
                            setCaptureEvents(event.target.value)
                          }
                          spellCheck={false}
                        />
                        <p className="text-xs text-muted-foreground">
                          Exact names separated by commas. * captures all; blank
                          forwards no notifications. Connection health is always
                          reported.
                        </p>
                      </div>
                      <div className="space-y-2">
                        <Label htmlFor={`${id}-objects`}>
                          Object subscriptions (JSON, optional)
                        </Label>
                        <Textarea
                          id={`${id}-objects`}
                          value={objects}
                          onChange={(event) => setObjects(event.target.value)}
                          spellCheck={false}
                        />
                        <p className="text-xs text-muted-foreground">
                          Blank uses printer defaults. Map object names to null
                          for all fields or to field lists; an empty object
                          subscribes to none.
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <Checkbox
                          id={`${id}-log-send`}
                          checked={logSend}
                          onCheckedChange={(value) =>
                            setLogSend(value === true)
                          }
                        />
                        <Label htmlFor={`${id}-log-send`}>
                          Log sent messages
                        </Label>
                      </div>
                      <div className="flex items-center gap-2">
                        <Checkbox
                          id={`${id}-log-receive`}
                          checked={logReceive}
                          onCheckedChange={(value) =>
                            setLogReceive(value === true)
                          }
                        />
                        <Label htmlFor={`${id}-log-receive`}>
                          Log received messages
                        </Label>
                      </div>
                      <div className="space-y-2">
                        <Label htmlFor={`${id}-log-events`}>
                          Log events / methods
                        </Label>
                        <Input
                          id={`${id}-log-events`}
                          value={logEvents}
                          onChange={(event) => setLogEvents(event.target.value)}
                        />
                        <p className="text-xs text-muted-foreground">
                          Independent of capture: * logs all selected
                          directions; blank logs none. Response logs use their
                          request method.
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <Checkbox
                          id={`${id}-log-payload`}
                          checked={logPayload}
                          onCheckedChange={(value) =>
                            setLogPayload(value === true)
                          }
                        />
                        <Label htmlFor={`${id}-log-payload`}>
                          Log payloads (redacted)
                        </Label>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </fieldset>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <LoadingButton
            type="submit"
            loading={save.isPending}
            disabled={conflict || reload.isPending || !fields.name.trim()}
          >
            Save printer
          </LoadingButton>
          <Button
            type="button"
            variant="outline"
            disabled={save.isPending || reload.isPending}
            onClick={onClose}
          >
            Cancel
          </Button>
          {conflict && (
            <Button
              type="button"
              variant="outline"
              onClick={() => setReloadOpen(true)}
            >
              Reload latest
            </Button>
          )}
        </div>
      </form>
      {printer && (
        <dl className="grid grid-cols-2 gap-2 border-t pt-4 text-sm">
          {(
            [
              ["ID", printer.id],
              ["Version", printer.version],
              ["Detected name", printer.detected_name],
              ["Detected model", printer.detected_model],
              ["Detected firmware", printer.detected_version],
              ["Detected at", formatTimestamp(printer.detected_at)],
              ["Created", formatTimestamp(printer.created_at)],
              ["Updated", formatTimestamp(printer.updated_at)],
            ] as const
          ).map(([label, value]) => (
            <div key={label} className="col-span-2 grid grid-cols-2 gap-2">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="break-all">{value ?? "—"}</dd>
            </div>
          ))}
        </dl>
      )}
      <ConfirmDialog
        open={reloadOpen}
        onOpenChange={setReloadOpen}
        title="Discard edits and reload?"
        description="Your unsaved edits will be replaced with the latest printer details."
        confirmLabel="Discard and reload"
        pending={reload.isPending}
        onConfirm={() => reload.mutate()}
      />
    </DetailPanel>
  )
}
