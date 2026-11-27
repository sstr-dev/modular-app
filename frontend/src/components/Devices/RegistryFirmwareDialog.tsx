import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Download, ExternalLink } from "lucide-react"
import { DevicesService, type RegistryImportResult } from "@/client"
import { devicesRegistryFirmwareOptions } from "@/client/@tanstack/react-query.gen"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import useCustomToast from "@/hooks/useCustomToast"
import { invalidate } from "@/lib/queryKeys"
import { formatBytes } from "@/lib/utils"
import { formatTimestamp, getErrorMessage, handleError } from "@/utils"
import { firmwareKeys } from "./queryKeys"

/**
 * Versions of the firmware package that CI publishes (Forgejo registry);
 * "Import" stores a version's images like an upload. Nothing is installed.
 */
export function RegistryFirmwareDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const registry = useQuery({
    ...devicesRegistryFirmwareOptions(),
    retry: false,
  })
  const importing = useMutation({
    mutationFn: async (version: string) =>
      (await DevicesService.importRegistryFirmware({ body: { version } }))
        .data as RegistryImportResult,
    onSuccess: (result, version) => {
      const count = result.created.length
      if (count)
        showSuccessToast(
          `Imported ${count} image${count === 1 ? "" : "s"} of ${version}`,
        )
      for (const item of result.skipped)
        if (item.reason !== "already here")
          showErrorToast(`${item.name}: ${item.reason}`)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      invalidate(queryClient, firmwareKeys)
      void registry.refetch()
    },
  })
  const data = registry.data
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Firmware from the registry</DialogTitle>
          <DialogDescription>
            {data
              ? `Latest versions of ${data.package} in ${data.source}, built by CI. Import stores the images here; install them with “Update firmware” on the devices.`
              : "Versions that CI publishes to the package registry."}
          </DialogDescription>
        </DialogHeader>
        {registry.isPending && (
          <p className="text-sm text-muted-foreground">Reading the registry…</p>
        )}
        {registry.isError && (
          <p className="text-sm text-destructive">
            {getErrorMessage(registry.error)}
            {". "}
            Set it up under App settings → Forgejo packages.
          </p>
        )}
        {data && !data.releases.length && (
          <p className="text-sm text-muted-foreground">
            No versions of {data.package} yet.
          </p>
        )}
        {data && data.releases.length > 0 && (
          <ul className="divide-y rounded-md border text-sm">
            {data.releases.map((release) => {
              const missing = release.files.filter((file) => !file.firmware_id)
              return (
                <li key={release.version} className="flex gap-3 p-3">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{release.version}</span>
                      {release.created_at && (
                        <span className="text-xs text-muted-foreground">
                          {formatTimestamp(release.created_at)}
                        </span>
                      )}
                      {release.url && (
                        <a
                          href={release.url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-muted-foreground hover:text-foreground"
                          aria-label={`Open ${release.version} in ${data.source}`}
                        >
                          <ExternalLink className="size-3.5" />
                        </a>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {release.files.map((file) => (
                        <Badge
                          key={file.name}
                          variant={file.firmware_id ? "success" : "outline"}
                          title={file.firmware_id ? "Imported" : "Not here yet"}
                        >
                          {file.name}
                          {file.size ? ` · ${formatBytes(file.size)}` : ""}
                        </Badge>
                      ))}
                      {!release.files.length && (
                        <span className="text-xs text-muted-foreground">
                          No images
                        </span>
                      )}
                    </div>
                  </div>
                  <Button
                    size="sm"
                    variant={missing.length ? "default" : "outline"}
                    disabled={!missing.length || importing.isPending}
                    onClick={() => importing.mutate(release.version)}
                  >
                    <Download />
                    {missing.length ? "Import" : "Imported"}
                  </Button>
                </li>
              )
            })}
          </ul>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
