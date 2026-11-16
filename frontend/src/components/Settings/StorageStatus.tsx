import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import type { Disk } from "@/client"
import {
  settingsCleanupStorageIntegrityMutation,
  settingsReadStorageIntegrityOptions,
  settingsReadStorageIntegrityQueryKey,
  settingsReadStorageOptions,
  settingsReadStorageQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import useCustomToast from "@/hooks/useCustomToast"
import { allOf, invalidate } from "@/lib/queryKeys"
import { formatBytes } from "@/lib/utils"
import { handleError } from "@/utils"

const BACKENDS: Record<string, string> = {
  local: "Local directory",
  s3: "S3-compatible",
}

/** Storage backend, usage per namespace and free space (read-only). */
export function StorageStatus() {
  const query = useQuery({
    ...settingsReadStorageOptions({ timeout: 60000 }),
    retry: false,
    refetchOnWindowFocus: false,
  })
  const status = query.data
  const total = status?.namespaces.reduce(
    (sum, item) => ({
      blobs: sum.blobs + item.blobs,
      bytes: sum.bytes + item.bytes,
    }),
    { blobs: 0, bytes: 0 },
  )
  return (
    <div className="max-w-3xl space-y-6">
      <QueryState
        pending={query.isPending}
        error={query.isError}
        loadingMessage="Reading storage…"
        errorMessage="Unable to read the storage state."
        onRetry={() => void query.refetch()}
      />
      {status && total && (
        <>
          <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-[auto_1fr]">
            <dt className="text-muted-foreground">Backend</dt>
            <dd>
              <Badge variant="secondary">
                {BACKENDS[status.backend] ?? status.backend}
              </Badge>
            </dd>
            <dt className="text-muted-foreground">Location</dt>
            <dd className="break-all font-mono text-xs">{status.location}</dd>
            {status.storage_disk && (
              <DiskRow label="Disk" disk={status.storage_disk} />
            )}
            {status.staging_disk && (
              <DiskRow label="Upload staging" disk={status.staging_disk} />
            )}
            <dt className="text-muted-foreground">Largest staged upload</dt>
            <dd>{formatBytes(status.max_staged_bytes)}</dd>
          </dl>
          {status.error && (
            <ErrorNotice>Storage is not reachable: {status.error}</ErrorNotice>
          )}
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Namespace</TableHead>
                <TableHead className="text-right">Files</TableHead>
                <TableHead className="text-right">Size</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {status.namespaces.length === 0 && (
                <TableRow>
                  <TableCell colSpan={3} className="text-muted-foreground">
                    No stored files yet.
                  </TableCell>
                </TableRow>
              )}
              {status.namespaces.map((item) => (
                <TableRow key={item.namespace}>
                  <TableCell className="font-mono text-xs">
                    {item.namespace}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {item.blobs}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatBytes(item.bytes)}
                  </TableCell>
                </TableRow>
              ))}
              {status.namespaces.length > 1 && (
                <TableRow className="font-medium">
                  <TableCell>Total</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {total.blobs}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatBytes(total.bytes)}
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
          {status.truncated && (
            <p className="text-sm text-muted-foreground">
              Counting stopped early; the totals are lower bounds.
            </p>
          )}
          <p className="text-sm text-muted-foreground">
            Identical contents are stored once, so sizes can be smaller than the
            sum of the files. The backend is configured with environment
            variables (<code>STORAGE_BACKEND</code>, <code>STORAGE_DIR</code>,{" "}
            <code>S3_*</code>). To switch to S3, set the variables, copy the
            existing files with{" "}
            <code>uv run python -m app.core.storage.migrate</code> and restart.
          </p>
          <Button
            variant="outline"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
          >
            Refresh
          </Button>
        </>
      )}
      <Integrity />
    </div>
  )
}

function DiskRow({ label, disk }: { label: string; disk: Disk }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd>
        {formatBytes(disk.free_bytes)} free of {formatBytes(disk.total_bytes)}
        <span className="block break-all font-mono text-xs text-muted-foreground">
          {disk.path}
        </span>
      </dd>
    </>
  )
}

function Integrity() {
  const confirm = useConfirm()
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const [verifyHashes, setVerifyHashes] = useState(false)
  const query = useQuery({
    ...settingsReadStorageIntegrityOptions({
      query: { verify_hashes: verifyHashes },
      timeout: 0,
    }),
    enabled: false,
    retry: false,
  })
  const cleanup = useMutation({
    ...settingsCleanupStorageIntegrityMutation({ timeout: 0 }),
    onError: handleError.bind(showErrorToast),
    onSuccess: async (result) => {
      const totals = result.namespaces.reduce(
        (sum, item) => ({
          removed: sum.removed + item.removed,
          bytes: sum.bytes + item.removed_bytes,
          protected: sum.protected + item.protected,
        }),
        { removed: 0, bytes: 0, protected: 0 },
      )
      if (result.error) showErrorToast(result.error)
      else
        showSuccessToast(
          `Removed ${totals.removed} orphaned ${totals.removed === 1 ? "file" : "files"} (${formatBytes(totals.bytes)}).` +
            (totals.protected > 0
              ? ` ${totals.protected} ${totals.protected === 1 ? "was" : "were"} kept: changed within the last hour, without a known modification time, or newly referenced.`
              : ""),
        )
      await invalidate(queryClient, [
        allOf(settingsReadStorageQueryKey),
        allOf(settingsReadStorageIntegrityQueryKey),
      ])
      await query.refetch()
    },
  })
  const report = query.data
  const busy = query.isFetching || cleanup.isPending
  return (
    <section className="space-y-4" aria-label="Integrity">
      <h3 className="font-medium">Integrity</h3>
      <p className="text-sm text-muted-foreground">
        Check database references and stored contents. Cleanup rechecks
        references and protects files modified within the last hour or without a
        known modification time.
      </p>
      <label
        htmlFor="storage-verify-hashes"
        className="flex items-center gap-2 text-sm"
      >
        <Checkbox
          id="storage-verify-hashes"
          checked={verifyHashes}
          disabled={busy}
          onCheckedChange={(checked) => setVerifyHashes(checked === true)}
        />
        Verify content hashes (up to 256 MiB per check)
      </label>
      <div className="flex flex-wrap gap-2">
        <LoadingButton
          loading={query.isFetching}
          disabled={busy}
          onClick={() => void query.refetch()}
        >
          Check
        </LoadingButton>
        <LoadingButton
          variant="destructive"
          loading={cleanup.isPending}
          disabled={
            busy ||
            query.isError ||
            !!report?.error ||
            !report?.namespaces.some((item) => item.orphaned > 0)
          }
          onClick={async () => {
            if (
              await confirm({
                title: "Remove orphaned files?",
                description:
                  "Permanently remove unreferenced files older than one hour. Recent files and namespaces without registered references are protected.",
                confirmLabel: "Remove orphaned files",
                destructive: true,
              })
            )
              cleanup.mutate({})
          }}
        >
          Remove orphaned files
        </LoadingButton>
      </div>
      <QueryState
        pending={query.isFetching}
        error={query.isError}
        loadingMessage="Checking storage…"
        errorMessage="Unable to check storage integrity."
        onRetry={() => void query.refetch()}
      />
      {report?.error && <ErrorNotice>{report.error}</ErrorNotice>}
      {report && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Namespace</TableHead>
              <TableHead>Missing</TableHead>
              <TableHead>Orphaned</TableHead>
              <TableHead>Orphaned size</TableHead>
              <TableHead>Corrupt / checked</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {report.namespaces.map((item) => (
              <TableRow key={item.namespace}>
                <TableCell>
                  {item.namespace}
                  {!item.registered && " (not registered; skipped)"}
                </TableCell>
                <TableCell>{item.missing}</TableCell>
                <TableCell>
                  {item.orphaned}
                  {cleanup.data?.namespaces
                    .filter((result) => result.namespace === item.namespace)
                    .map((result) => (
                      <span
                        key={result.namespace}
                        className="block text-xs text-muted-foreground"
                      >
                        Last cleanup: {result.removed} removed,{" "}
                        {result.protected} protected
                      </span>
                    ))}
                </TableCell>
                <TableCell>{formatBytes(item.orphaned_bytes)}</TableCell>
                <TableCell>
                  {item.corrupt} / {item.hashes_checked}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {(report?.truncated || report?.hash_truncated) && (
        <p className="text-sm text-muted-foreground">
          Scan limit reached. Results are partial; unchecked contents may still
          contain errors.
        </p>
      )}
    </section>
  )
}
