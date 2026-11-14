import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link2, Unlink } from "lucide-react"
import { useState } from "react"
import { type FilamentProfilePublic, NfcService, type TagOwner } from "@/client"
import { spoolInventoryReadSpoolsQueryKey } from "@/client/@tanstack/react-query.gen"
import { WarningNotice } from "@/components/Common/Notice"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import { Swatch } from "@/components/Printers/Filament/Filament"
import {
  INVENTORY_LABELS,
  spoolDetails,
  useInventoryStatus,
  useSpools,
} from "@/components/Printers/Inventory/SpoolInventory"
import { WeighSpoolButton } from "@/components/Printers/Inventory/SpoolWeights"
import { Badge } from "@/components/ui/badge"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { handleError } from "@/utils"

/** Select value of an assignment target: "spool:21" or "profile:<uuid>". */
function targetOf(owner: TagOwner): string {
  if (owner.spool) return `spool:${owner.spool.id}`
  if (owner.profile_id) return `profile:${owner.profile_id}`
  return ""
}

/** Spool or profile a tag UID belongs to, and assigning it (ID tags). */
export function TagOwnerPanel({
  owner: initial,
  profiles,
}: {
  owner: TagOwner
  profiles: FilamentProfilePublic[]
}) {
  const { can } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const status = useInventoryStatus()
  const ready = !!status.data?.reachable
  const spools = useSpools(ready)
  const [owner, setOwner] = useState(initial)
  const [target, setTarget] = useState(targetOf(initial))
  const inventory = status.data?.label ?? "inventory"
  const profile = profiles.find((item) => item.id === owner.profile_id)
  const refresh = () =>
    invalidate(cache, [allOf(spoolInventoryReadSpoolsQueryKey)])
  const assign = useMutation({
    mutationFn: async () => {
      const [kind, id] = target.split(":")
      return (
        await NfcService.assignTag({
          path: { uid: owner.uid },
          body:
            kind === "spool" ? { spool_id: Number(id) } : { profile_id: id },
        })
      ).data
    },
    onSuccess: (result) => {
      setOwner(result)
      showSuccessToast(`Tag ${result.uid} assigned`)
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const release = useMutation({
    mutationFn: async () => NfcService.releaseTag({ path: { uid: owner.uid } }),
    onSuccess: () => {
      setOwner({ ...owner, source: null, spool: null, profile_id: null })
      setTarget("")
      showSuccessToast(`Assignment of tag ${owner.uid} removed`)
      void refresh()
    },
    onError: handleError.bind(showErrorToast),
  })
  const options = [
    ...(spools.data ?? []).map((spool) => ({
      value: `spool:${spool.id}`,
      label: `Spool #${spool.id} ${spool.name}`,
      description: spoolDetails(spool),
      icon: <Swatch hex={spool.color_hex} />,
      keywords: [spool.location ?? "", spool.color_hex ?? ""],
    })),
    ...profiles.map((item) => ({
      value: `profile:${item.id}`,
      label: `Profile ${item.name}`,
      description: [item.material, item.manufacturer]
        .filter(Boolean)
        .join(" · "),
      icon: <Swatch hex={item.color_hex} />,
    })),
  ]
  return (
    <div className="space-y-3 rounded-md border p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">Assigned to</span>
        {owner.spool ? (
          <>
            <Swatch hex={owner.spool.color_hex} />
            <span>
              Spool #{owner.spool.id} {owner.spool.name}
            </span>
            {owner.source === "inventory" && (
              <Badge variant="secondary">
                stored in{" "}
                {INVENTORY_LABELS[status.data?.provider ?? ""] ?? inventory}
              </Badge>
            )}
          </>
        ) : profile ? (
          <>
            <Swatch hex={profile.color_hex} />
            <span>Profile {profile.name}</span>
          </>
        ) : (
          <span className="text-muted-foreground">nothing yet</span>
        )}
      </div>
      {owner.spool && (
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span>{spoolDetails(owner.spool)}</span>
          <WeighSpoolButton spool={owner.spool} label={inventory} />
        </div>
      )}
      {owner.error && (
        <WarningNotice>Assignment unknown: {owner.error}</WarningNotice>
      )}
      {can("printers:operate") && (
        <div className="flex flex-wrap items-end gap-2">
          <div className="w-full max-w-md min-w-0 space-y-2">
            <Label htmlFor="tag-target">Assign tag {owner.uid} to</Label>
            <SearchableSelect
              id="tag-target"
              value={target}
              onValueChange={setTarget}
              options={options}
              placeholder={
                status.data?.enabled && !spools.data
                  ? "Loading spools…"
                  : "Select a spool or profile"
              }
              searchPlaceholder="Search spools and profiles…"
              emptyMessage="No matching spool or profile."
            />
          </div>
          <LoadingButton
            loading={assign.isPending}
            disabled={!target || target === targetOf(owner)}
            onClick={() => assign.mutate()}
          >
            <Link2 /> Assign
          </LoadingButton>
          {owner.source && (
            <LoadingButton
              variant="outline"
              loading={release.isPending}
              onClick={() => release.mutate()}
            >
              <Unlink /> Remove
            </LoadingButton>
          )}
        </div>
      )}
    </div>
  )
}
