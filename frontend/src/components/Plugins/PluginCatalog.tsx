import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Settings2 } from "lucide-react"
import { useState } from "react"
import {
  type PluginCatalogEntry,
  type PluginCatalogListing,
  PluginsService,
} from "@/client"
import {
  pluginsReadPluginCatalogOptions,
  pluginsReadPluginCatalogQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { ErrorNotice } from "@/components/Common/Notice"
import { LoadingState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { formatBytes } from "@/lib/utils"
import { getErrorMessage } from "@/utils"
import { CatalogSourcesDialog } from "./CatalogSourcesDialog"
import { installKeys } from "./queryKeys"

type Installing = { catalog: string; entry: PluginCatalogEntry }

/** Modal with the plugins of the default and added catalogs; installs new ones only. */
export function PluginCatalogDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const confirm = useConfirm()
  const { showSuccessToast } = useCustomToast()
  const [managing, setManaging] = useState(false)
  const catalog = useQuery({
    ...pluginsReadPluginCatalogOptions(),
    retry: false,
  })
  const install = useMutation({
    mutationFn: ({ catalog, entry }: Installing) =>
      PluginsService.installCatalogPlugin({
        body: { catalog, id: entry.id, version: entry.version },
      }),
    onSuccess: async (_data, { entry }) => {
      showSuccessToast(`${entry.name} ${entry.version} installed`)
      await invalidate(queryClient, [
        ...installKeys,
        pluginsReadPluginCatalogQueryKey(),
      ])
    },
  })
  async function onInstall(
    listing: PluginCatalogListing,
    entry: PluginCatalogEntry,
  ) {
    install.reset()
    const confirmed = await confirm({
      title: `Install ${entry.name} ${entry.version}?`,
      description: `From catalog ${listing.name} (${listing.location}). Plugins run inside the application with full access to its data. Install only plugins you trust. The plugin starts after you enable it.`,
      confirmLabel: "Install",
    })
    if (confirmed) install.mutate({ catalog: listing.key, entry })
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !install.isPending) onClose()
      }}
    >
      <DialogContent className="flex max-h-[85vh] flex-col sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>Plugin catalog</DialogTitle>
          <DialogDescription>
            Downloads are checked against the catalog checksum. Installed
            plugins are updated by uploading a new version.
          </DialogDescription>
        </DialogHeader>
        <div className="flex justify-end">
          <Button variant="outline" size="sm" onClick={() => setManaging(true)}>
            <Settings2 />
            Manage catalogs
          </Button>
        </div>
        <div className="-mx-1 min-h-0 flex-1 space-y-4 overflow-y-auto px-1">
          {catalog.isPending && (
            <LoadingState
              message="Loading plugin catalog…"
              shape="lines"
              rows={2}
            />
          )}
          {catalog.isError && (
            <ErrorNotice>{getErrorMessage(catalog.error)}</ErrorNotice>
          )}
          {catalog.data?.catalogs.length === 0 && (
            <p className="text-sm text-muted-foreground">
              No catalogs. Set up Settings → Forgejo packages for the default
              catalog, or add one.
            </p>
          )}
          {catalog.data?.catalogs.map((listing) => (
            <div key={listing.key} className="space-y-1">
              <h3 className="flex flex-wrap items-baseline gap-2 font-medium">
                {listing.name}
                <span className="break-all text-xs font-normal text-muted-foreground">
                  {listing.location}
                </span>
              </h3>
              {listing.error && <ErrorNotice>{listing.error}</ErrorNotice>}
              {!listing.error && listing.plugins.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  This catalog lists no plugins.
                </p>
              )}
              <ul className="divide-y">
                {listing.plugins.map((entry) => (
                  <li
                    key={entry.id}
                    className="flex flex-wrap items-start justify-between gap-3 py-3"
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">{entry.name}</span>
                        <span className="text-xs text-muted-foreground">
                          {entry.version} · {formatBytes(entry.size)}
                          {entry.license && ` · ${entry.license}`}
                        </span>
                        <CatalogBadge
                          entry={entry}
                          appVersion={catalog.data.app_version}
                        />
                      </div>
                      {entry.description && (
                        <p className="text-sm text-muted-foreground">
                          {entry.description}
                        </p>
                      )}
                    </div>
                    {!entry.installed_version && (
                      <LoadingButton
                        size="sm"
                        variant="outline"
                        loading={
                          install.isPending &&
                          install.variables?.catalog === listing.key &&
                          install.variables.entry.id === entry.id
                        }
                        disabled={
                          install.isPending ||
                          entry.compatibility === "incompatible"
                        }
                        onClick={() => void onInstall(listing, entry)}
                      >
                        Install
                      </LoadingButton>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {install.isError && (
            <ErrorNotice>{getErrorMessage(install.error)}</ErrorNotice>
          )}
        </div>
        {managing && (
          <CatalogSourcesDialog onClose={() => setManaging(false)} />
        )}
      </DialogContent>
    </Dialog>
  )
}

function CatalogBadge({
  entry,
  appVersion,
}: {
  entry: PluginCatalogEntry
  appVersion: string
}) {
  if (entry.update_available)
    return (
      <Badge variant="warning">
        Installed {entry.installed_version}, update available
      </Badge>
    )
  if (entry.installed_version)
    return <Badge variant="success">Installed {entry.installed_version}</Badge>
  if (entry.compatibility === "incompatible")
    return (
      <Badge variant="danger">
        Requires version {entry.min_app_version} (running {appVersion})
      </Badge>
    )
  if (entry.compatibility === "unknown")
    return (
      <Badge variant="outline">
        Requires {entry.min_app_version}; not checked on {appVersion}
      </Badge>
    )
  return null
}
