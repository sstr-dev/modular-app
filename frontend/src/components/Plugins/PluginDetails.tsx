import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { useEffect, useRef, useState } from "react"
import { type PluginPublic, PluginsService } from "@/client"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { DetailPanel } from "@/components/Common/DetailPanel"
import { Disclosure } from "@/components/Common/Disclosure"
import { JsonEditor, parseJson } from "@/components/Common/JsonEditor"
import { ErrorNotice } from "@/components/Common/Notice"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { Switch } from "@/components/ui/switch"
import useCustomToast from "@/hooks/useCustomToast"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { invalidate } from "@/lib/queryKeys"
import { getErrorMessage } from "@/utils"
import { PluginStatusBadge } from "./PluginStatusBadge"
import { pluginKeys } from "./queryKeys"

/** Side panel for one plugin: lifecycle, navigation and JSON configuration. */
export function PluginDetails({
  plugin,
  onClose,
}: {
  plugin: PluginPublic
  onClose: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [config, setConfig] = useState(JSON.stringify(plugin.config, null, 2))
  const [validation, setValidation] = useState("")
  const dirty = useRef(false)
  useEffect(() => {
    if (!dirty.current) setConfig(JSON.stringify(plugin.config, null, 2))
  }, [plugin.config])
  const confirm = useConfirm()
  const { confirmDiscard } = useUnsavedChanges(
    () => dirty.current,
    "plugin configuration",
  )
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
      await invalidate(cache, pluginKeys)
    },
  })
  return (
    <DetailPanel
      open
      title={plugin.name}
      description={`Plugin ${plugin.id} · ${plugin.version}`}
      onOpenChange={async (open) => {
        if (!open && !mutation.isPending && (await confirmDiscard())) onClose()
      }}
    >
      <section className="space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-xl font-semibold">{plugin.name}</h2>
            <p className="text-sm text-muted-foreground">
              Version {plugin.version}
            </p>
          </div>
          <PluginStatusBadge status={plugin.status} />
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
        {plugin.error && <ErrorNotice>{plugin.error}</ErrorNotice>}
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
            onClick={async () => {
              if (
                await confirm({
                  title: `Stop “${plugin.name}”?`,
                  description: "Its configuration and saved data will be kept.",
                  confirmLabel: "Stop plugin",
                })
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
            <ErrorNotice>
              {validation || getErrorMessage(mutation.error)}
            </ErrorNotice>
          )}
          <div className="flex gap-2">
            <LoadingButton type="submit" loading={mutation.isPending}>
              Save configuration
            </LoadingButton>
            <Button
              type="button"
              variant="outline"
              disabled={mutation.isPending}
              onClick={async () => {
                if (await confirmDiscard()) {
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
          <Disclosure bordered summary="Configuration schema">
            <pre className="overflow-auto whitespace-pre-wrap break-all font-mono text-xs">
              {JSON.stringify(plugin.config_schema, null, 2)}
            </pre>
          </Disclosure>
        </form>
      </section>
    </DetailPanel>
  )
}
