import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Store } from "lucide-react"
import { useId, useRef, useState } from "react"
import { PluginsService } from "@/client"
import { pluginsReadPluginSettingsOptions } from "@/client/@tanstack/react-query.gen"
import { ErrorNotice } from "@/components/Common/Notice"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { getErrorMessage } from "@/utils"
import { PluginCatalogDialog } from "./PluginCatalog"
import { installKeys } from "./queryKeys"

const MAX_ZIP_BYTES = 20 * 1024 * 1024

/** ZIP upload, plus the status of the watched plugin folder. */
export function PluginInstallation() {
  const id = useId()
  const queryClient = useQueryClient()
  const { showSuccessToast } = useCustomToast()
  const [file, setFile] = useState<File | null>(null)
  const [browsing, setBrowsing] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const settings = useQuery({
    ...pluginsReadPluginSettingsOptions(),
    refetchInterval: 30000,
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
      await invalidate(queryClient, installKeys)
    },
  })
  const tooLarge = !!file && file.size > MAX_ZIP_BYTES
  return (
    <section className={cardVariants({ className: "space-y-3 p-5" })}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <h2 className="text-lg font-semibold">Install plugin</h2>
          <p className="text-sm text-muted-foreground">
            Choose one from a plugin catalog, or upload a trusted Python plugin
            as a ZIP file (maximum 20 MiB).
          </p>
        </div>
        <Button variant="outline" onClick={() => setBrowsing(true)}>
          <Store />
          Browse catalog
        </Button>
      </div>
      {browsing && <PluginCatalogDialog onClose={() => setBrowsing(false)} />}
      <Label htmlFor={id}>Plugin ZIP</Label>
      <Input
        id={id}
        type="file"
        accept=".zip"
        ref={input}
        disabled={install.isPending}
        aria-invalid={tooLarge}
        onChange={(event) => {
          setFile(event.target.files?.[0] ?? null)
          install.reset()
        }}
      />
      <LoadingButton
        loading={install.isPending}
        disabled={!file || tooLarge}
        onClick={() => install.mutate()}
      >
        Install plugin
      </LoadingButton>
      {tooLarge && <ErrorNotice>ZIP exceeds 20 MiB.</ErrorNotice>}
      {install.isError && (
        <ErrorNotice>{getErrorMessage(install.error)}</ErrorNotice>
      )}
      {settings.isError && (
        <ErrorNotice>Unable to load plugin directory settings.</ErrorNotice>
      )}
      {settings.data?.plugins_dir && (
        <p className="text-sm text-muted-foreground">
          Plugin folder: <code>{settings.data.plugins_dir}</code>. Packages
          placed here are detected automatically.
        </p>
      )}
      {settings.data?.dev_dir && (
        <p className="text-sm text-muted-foreground">
          Development folder: <code>{settings.data.dev_dir}</code>. Plugins
          there are loaded from their source files, win over installed ones with
          the same ID and reload within seconds after a change.
        </p>
      )}
      {Object.entries(settings.data?.errors ?? {}).map(([plugin, error]) => (
        <ErrorNotice key={plugin}>
          {plugin}: {error}
        </ErrorNotice>
      ))}
    </section>
  )
}
