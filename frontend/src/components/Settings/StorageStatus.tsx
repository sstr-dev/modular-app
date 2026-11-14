import { useQuery } from "@tanstack/react-query"
import type { Disk } from "@/client"
import { settingsReadStorageOptions } from "@/client/@tanstack/react-query.gen"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { formatBytes } from "@/lib/utils"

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
