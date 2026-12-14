import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import {
  type AssetEventPublic,
  type AssetPublic,
  type AssetStatus,
  AssetsService,
} from "@/client"
import { assetsListEventsOptions } from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { Pager } from "@/components/Common/Pager"
import { QueryState } from "@/components/Common/QueryState"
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
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import useCustomToast from "@/hooks/useCustomToast"
import { formatTimestamp, handleError } from "@/utils"
import {
  refreshAssets,
  statusLabels,
  statusVariant,
  transitions,
} from "./common"

export function AssetStatusBadge({ status }: { status: AssetStatus }) {
  return <Badge variant={statusVariant(status)}>{statusLabels[status]}</Badge>
}

/** Move an asset to one of the statuses its current status allows. */
export function StatusDialog({
  asset,
  onClose,
}: {
  asset: AssetPublic
  onClose: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const targets = transitions[asset.status]
  const [status, setStatus] = useState<AssetStatus | "">(targets[0] ?? "")
  const [note, setNote] = useState("")
  const save = useMutation({
    mutationFn: async () =>
      (
        await AssetsService.changeStatus({
          path: { asset_id: asset.id },
          body: { status: status as AssetStatus, note: note.trim() || null },
        })
      ).data,
    onSuccess: (saved) => {
      showSuccessToast(`Status: ${statusLabels[saved.status]}`)
      void refreshAssets(cache)
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !save.isPending) onClose()
      }}
    >
      <DialogContent className="sm:max-w-md" showCloseButton={!save.isPending}>
        <DialogHeader>
          <DialogTitle>Change status of {asset.name}</DialogTitle>
          <DialogDescription>
            Currently {statusLabels[asset.status].toLowerCase()}. The change and
            the note go to the history.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (status) save.mutate()
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="asset-new-status">New status</Label>
            <NativeSelect
              id="asset-new-status"
              value={status}
              onChange={(event) => setStatus(event.target.value as AssetStatus)}
            >
              {targets.map((target) => (
                <option key={target} value={target}>
                  {statusLabels[target]}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="space-y-2">
            <Label htmlFor="asset-status-note">Note (optional)</Label>
            <Textarea
              id="asset-status-note"
              rows={3}
              maxLength={2000}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={save.isPending}
              disabled={!status}
            >
              Change status
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

const eventLabels: Record<AssetEventPublic["kind"], string> = {
  created: "Created",
  status: "Status changed",
  updated: "Updated",
  note: "Note",
  maintenance: "Maintenance",
}

const fieldLabels: Record<string, string> = {
  type_id: "type",
  model_id: "model",
  location_id: "location",
  person_id: "assigned to",
  parent_id: "installed in",
  supplier_id: "supplier",
  extra_fields: "custom fields",
}

function describeChange(field: string, change: unknown): string {
  const label = fieldLabels[field] ?? field.replaceAll("_", " ")
  if (!Array.isArray(change) || change.length !== 2) return label
  const [before, after] = change
  // References are ids; show only that they changed.
  if (field.endsWith("_id") || typeof after === "object") return label
  const show = (value: unknown) =>
    value === null || value === "" ? "—" : String(value)
  if (field === "status")
    return `${statusLabels[before as AssetStatus] ?? "—"} → ${statusLabels[after as AssetStatus] ?? show(after)}`
  return `${label}: ${show(before)} → ${show(after)}`
}

const PAGE_SIZE = 20

/** History of one asset with a field to add notes. */
export function AssetHistory({
  assetId,
  canWrite,
  limit,
  onShowAll,
}: {
  assetId: string
  canWrite: boolean
  /** Show only the newest entries (overview) with a "Show all" button. */
  limit?: number
  onShowAll?: () => void
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [page, setPage] = useState(0)
  const [note, setNote] = useState("")
  const events = useQuery(
    assetsListEventsOptions({
      path: { asset_id: assetId },
      query: { skip: limit ? 0 : page * PAGE_SIZE, limit: limit ?? PAGE_SIZE },
    }),
  )
  const add = useMutation({
    mutationFn: () =>
      AssetsService.addNote({
        path: { asset_id: assetId },
        body: { note: note.trim() },
      }),
    onSuccess: () => {
      showSuccessToast("Note added")
      setNote("")
      setPage(0)
      void refreshAssets(cache)
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <div className="space-y-4">
      {canWrite && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (note.trim()) add.mutate()
          }}
        >
          <Label htmlFor="asset-note">Add note</Label>
          <Textarea
            id="asset-note"
            rows={2}
            maxLength={10000}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="e.g. battery replaced, moved for repair"
          />
          <LoadingButton
            type="submit"
            size="sm"
            loading={add.isPending}
            disabled={!note.trim()}
          >
            Add note
          </LoadingButton>
        </form>
      )}
      <QueryState
        pending={events.isPending}
        error={events.isError}
        loadingMessage="Loading history…"
        errorMessage="Could not load the history."
        onRetry={() => void events.refetch()}
      />
      {events.data && events.data.count === 0 && (
        <EmptyState compact title="No history yet" />
      )}
      {events.data && events.data.count > 0 && (
        <ol className="space-y-3">
          {events.data.data.map((event) => (
            <li key={event.id} className="rounded-md border p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{eventLabels[event.kind]}</span>
                <span className="text-xs text-muted-foreground">
                  {formatTimestamp(event.occurred_at)}
                  {event.actor_name ? ` · ${event.actor_name}` : ""}
                  {event.source !== "user" ? ` · ${event.source}` : ""}
                </span>
              </div>
              {event.kind !== "created" &&
                Object.keys(event.changes).length > 0 && (
                  <ul className="mt-1 list-disc pl-5 text-muted-foreground">
                    {Object.entries(event.changes).map(([field, change]) => (
                      <li key={field}>{describeChange(field, change)}</li>
                    ))}
                  </ul>
                )}
              {event.note && (
                <p className="mt-1 whitespace-pre-wrap">{event.note}</p>
              )}
            </li>
          ))}
        </ol>
      )}
      {events.data && limit && events.data.count > limit && onShowAll && (
        <Button type="button" variant="ghost" size="sm" onClick={onShowAll}>
          Show all {events.data.count} entries
        </Button>
      )}
      {events.data && !limit && (
        <Pager
          page={page}
          onPageChange={setPage}
          count={events.data.count}
          pageSize={PAGE_SIZE}
          noun="entries"
          hideWhenSinglePage
          busy={events.isFetching}
        />
      )}
    </div>
  )
}
