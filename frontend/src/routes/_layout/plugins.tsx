import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  createFileRoute,
  Link,
  redirect,
  useBlocker,
} from "@tanstack/react-router"
import { Plug, RefreshCw } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { type PluginPublic, PluginsService, UsersService } from "@/client"
import { JsonEditor, parseJson } from "@/components/Common/JsonEditor"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { StatusBadge } from "@/components/Common/StatusBadge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"

export const Route = createFileRoute("/_layout/plugins")({
  staticData: { breadcrumb: "Plugins" },
  component: Plugins,
  beforeLoad: async () => {
    const { data } = await UsersService.readUserMe()
    if (!data.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: `Plugins - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` }],
  }),
})

function errorMessage(error: unknown) {
  if (
    error &&
    typeof error === "object" &&
    "detail" in error &&
    typeof error.detail === "string"
  )
    return error.detail
  return "Unable to update the plugin. Check your connection and configuration."
}

function PluginEditor({ plugin }: { plugin: PluginPublic }) {
  const cache = useQueryClient()
  const { user } = useAuth()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [config, setConfig] = useState(JSON.stringify(plugin.config, null, 2))
  const [validation, setValidation] = useState("")
  const dirty = useRef(false)
  useEffect(() => {
    if (!dirty.current) setConfig(JSON.stringify(plugin.config, null, 2))
  }, [plugin.config])
  useBlocker({
    shouldBlockFn: () =>
      dirty.current && !window.confirm("Discard unsaved plugin configuration?"),
    enableBeforeUnload: () => dirty.current,
  })
  const mutation = useMutation({
    mutationFn: async (action: "start" | "stop" | "save" | "navigation") => {
      const path = { plugin_id: plugin.id }
      if (action === "navigation")
        return (
          await PluginsService.updatePluginNavigation({
            path,
            body: { show_in_nav: !plugin.show_in_nav },
          })
        ).data
      if (action === "start")
        return (await PluginsService.startPlugin({ path })).data
      if (action === "stop")
        return (await PluginsService.stopPlugin({ path })).data
      const parsed = parseJson(config, true)
      return (
        await PluginsService.configurePlugin({ path, body: { config: parsed } })
      ).data
    },
    onSuccess: async (saved, action) => {
      if (action === "save") {
        dirty.current = false
        setConfig(JSON.stringify(saved.config, null, 2))
      }
      if (saved.status === "error")
        showErrorToast(saved.error || "Plugin lifecycle failed")
      else
        showSuccessToast(
          action === "navigation"
            ? "Navigation updated"
            : action === "save"
              ? "Configuration saved"
              : action === "start"
                ? "Plugin started"
                : "Plugin stopped",
        )
      await Promise.all([
        cache.invalidateQueries({ queryKey: ["plugins", user?.id] }),
        cache.invalidateQueries({ queryKey: ["plugin_menu", user?.id] }),
      ])
    },
  })
  return (
    <section className="space-y-5 rounded-lg border p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold">{plugin.name}</h2>
          <p className="text-sm text-muted-foreground">
            Version {plugin.version}
          </p>
        </div>
        <StatusBadge
          status={plugin.status}
          variant={plugin.status === "running" ? "default" : "secondary"}
        />
      </div>
      <p className="text-muted-foreground">{plugin.description}</p>
      <dl className="flex flex-wrap gap-4 text-sm">
        {plugin.author && (
          <div>
            <dt className="text-muted-foreground">Author</dt>
            <dd>{plugin.author}</dd>
          </div>
        )}
        {plugin.license && (
          <div>
            <dt className="text-muted-foreground">License</dt>
            <dd>{plugin.license}</dd>
          </div>
        )}
        {plugin.homepage && (
          <div>
            <dt className="text-muted-foreground">Homepage</dt>
            <dd>
              <a
                className="underline"
                href={plugin.homepage}
                target="_blank"
                rel="noopener noreferrer"
              >
                Visit website
              </a>
            </dd>
          </div>
        )}
      </dl>
      <div className="flex items-center gap-2">
        <Switch
          id={`plugin-navigation-${plugin.id}`}
          checked={plugin.show_in_nav}
          disabled={mutation.isPending || !plugin.app_id}
          onCheckedChange={() => mutation.mutate("navigation")}
        />
        <Label htmlFor={`plugin-navigation-${plugin.id}`}>
          Show in navigation
        </Label>
      </div>
      {!plugin.app_id && (
        <p className="text-sm text-muted-foreground">
          Navigation requires a linked app.
        </p>
      )}
      {plugin.error && (
        <p role="alert" className="text-destructive">
          {plugin.error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={
            mutation.isPending || plugin.status === "running" || dirty.current
          }
          onClick={() => mutation.mutate("start")}
        >
          {plugin.enabled && plugin.status === "error"
            ? "Retry start"
            : "Start plugin"}
        </Button>
        <Button
          variant="outline"
          disabled={
            mutation.isPending ||
            (!plugin.enabled && plugin.status === "disabled")
          }
          onClick={() => {
            if (
              window.confirm(
                `Stop “${plugin.name}”? Its configuration and saved data will be kept.`,
              )
            )
              mutation.mutate("stop")
          }}
        >
          {!plugin.enabled && plugin.status === "error"
            ? "Retry stop"
            : "Stop plugin"}
        </Button>
        {plugin.app_id && plugin.status === "running" && (
          <Button variant="outline" asChild>
            <Link to="/applications" search={{ app: plugin.app_id }}>
              Open app
            </Link>
          </Button>
        )}
      </div>
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault()
          setValidation("")
          try {
            parseJson(config, true)
          } catch {
            setValidation("Enter a valid JSON object with finite numbers.")
            return
          }
          mutation.mutate("save")
        }}
      >
        <JsonEditor
          id={`plugin-config-${plugin.id}`}
          label="Configuration (JSON)"
          value={config}
          disabled={mutation.isPending}
          onChange={(event) => {
            dirty.current = true
            setConfig(event.target.value)
            setValidation("")
          }}
          help="Saving restarts an enabled plugin when its configuration changes."
        />
        {(validation || mutation.isError) && (
          <p role="alert" className="text-destructive">
            {validation || errorMessage(mutation.error)}
          </p>
        )}
        <div className="flex gap-2">
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Updating…" : "Save configuration"}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={mutation.isPending}
            onClick={() => {
              if (
                !dirty.current ||
                window.confirm("Discard unsaved plugin configuration?")
              ) {
                setConfig(JSON.stringify(plugin.config, null, 2))
                dirty.current = false
                setValidation("")
                mutation.reset()
              }
            }}
          >
            Reset changes
          </Button>
        </div>
        <details className="rounded-md border p-3 text-sm">
          <summary className="cursor-pointer">Configuration schema</summary>
          <pre className="mt-3 overflow-auto whitespace-pre-wrap break-all">
            {JSON.stringify(plugin.config_schema, null, 2)}
          </pre>
        </details>
      </form>
    </section>
  )
}

function PluginInstallation() {
  const { user } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast } = useCustomToast()
  const [file, setFile] = useState<File | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const settings = useQuery({
    queryKey: ["plugin_settings", user?.id],
    queryFn: async () => (await PluginsService.readPluginSettings()).data,
    enabled: !!user?.is_superuser,
    refetchInterval: 5000,
  })
  const install = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error("Select a ZIP file")
      return PluginsService.installPlugin({ body: { file } })
    },
    onSuccess: async () => {
      setFile(null)
      if (input.current) input.current.value = ""
      showSuccessToast("Plugin installed")
      await Promise.all([
        cache.invalidateQueries({ queryKey: ["plugins", user?.id] }),
        cache.invalidateQueries({ queryKey: ["plugin_settings", user?.id] }),
      ])
    },
  })
  return (
    <section className="space-y-3 rounded-lg border p-5">
      <h2 className="text-lg font-semibold">Install plugin</h2>
      <p className="text-sm text-muted-foreground">
        Upload a trusted Python plugin as a ZIP file (maximum 20 MiB).
      </p>
      <Label htmlFor="plugin-archive">Plugin ZIP</Label>
      <Input
        id="plugin-archive"
        type="file"
        accept=".zip"
        ref={input}
        disabled={install.isPending}
        onChange={(event) => {
          setFile(event.target.files?.[0] ?? null)
          install.reset()
        }}
      />
      <Button
        disabled={!file || install.isPending || file.size > 20 * 1024 * 1024}
        onClick={() => install.mutate()}
      >
        {install.isPending ? "Installing…" : "Install plugin"}
      </Button>
      {file && file.size > 20 * 1024 * 1024 && (
        <p role="alert">ZIP exceeds 20 MiB.</p>
      )}
      {install.isError && (
        <p role="alert" className="text-destructive">
          {errorMessage(install.error)}
        </p>
      )}
      {settings.isError && (
        <p role="alert">Unable to load plugin directory settings.</p>
      )}
      {settings.data?.plugins_dir && (
        <p className="text-sm text-muted-foreground">
          Plugin folder: <code>{settings.data.plugins_dir}</code>. Packages
          placed here are detected automatically.
        </p>
      )}
      {Object.entries(settings.data?.errors ?? {}).map(([id, error]) => (
        <p key={id} role="alert" className="text-destructive">
          {id}: {error}
        </p>
      ))}
    </section>
  )
}

function Plugins() {
  const { user } = useAuth()
  const plugins = useQuery({
    queryKey: ["plugins", user?.id],
    queryFn: async () => (await PluginsService.listPlugins()).data,
    enabled: !!user?.is_superuser,
    refetchInterval: 5000,
  })
  if (!user?.is_superuser)
    return <p role="alert">Only superusers can manage plugins.</p>
  return (
    <div className="space-y-6">
      <PageHeader
        title={
          <>
            <Plug className="size-6" />
            Plugins
          </>
        }
        description="Install, configure and control extensions."
        actions={
          <Button
            variant="outline"
            onClick={() => void plugins.refetch()}
            disabled={plugins.isFetching}
          >
            <RefreshCw className="size-4" />
            Refresh
          </Button>
        }
      />
      <PluginInstallation />
      <QueryState
        pending={plugins.isPending}
        error={plugins.isError}
        loadingMessage="Loading plugins…"
        errorMessage="Unable to load plugins."
        onRetry={() => void plugins.refetch()}
      />
      {plugins.data?.count === 0 && (
        <div className="rounded-lg border border-dashed p-8 text-center">
          <h2 className="font-semibold">No plugins installed</h2>
          <p className="mt-2 text-muted-foreground">
            Upload a plugin ZIP or place a package in the configured plugin
            folder.
          </p>
        </div>
      )}
      <div className="grid items-start gap-6 xl:grid-cols-2">
        {plugins.data?.data.map((plugin) => (
          <PluginEditor key={plugin.id} plugin={plugin} />
        ))}
      </div>
    </div>
  )
}
