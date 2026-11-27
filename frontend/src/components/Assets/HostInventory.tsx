import { useQuery } from "@tanstack/react-query"
import { ExternalLink } from "lucide-react"
import { useState } from "react"
import type {
  ExternalLinkPublic,
  InventoryRows,
  VulnerabilitySummary,
} from "@/client"
import {
  assetsHostInventoryListOptions,
  assetsHostInventoryOverviewOptions,
  assetsHostVulnerabilitiesOptions,
  assetsVulnerabilitySummaryOptions,
} from "@/client/@tanstack/react-query.gen"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useDebounced } from "@/hooks/useIntegrations"
import { getErrorMessage } from "@/utils"

type Severity = keyof Omit<VulnerabilitySummary, "total">

const SEVERITIES: [
  Severity,
  string,
  "danger" | "warning" | "info" | "secondary",
][] = [
  ["critical", "Critical", "danger"],
  ["high", "High", "warning"],
  ["medium", "Medium", "info"],
  ["low", "Low", "secondary"],
  ["other", "Not rated", "secondary"],
]

const variantOf = (severity?: string | null) =>
  SEVERITIES.find(([key]) => key === severity?.toLowerCase())?.[2] ??
  "secondary"

const day = (value?: string | null) =>
  value ? new Date(value).toLocaleDateString() : "—"

/** Host links of an asset: those whose source has inventory data (Wazuh). */
export const hostLinks = (links: ExternalLinkPublic[]) =>
  links.filter((item) => item.host_inventory && !item.missing)

/** Critical and high vulnerabilities per asset, for the asset list. */
export function useVulnerabilitySummaries() {
  const summaries = useQuery({
    ...assetsVulnerabilitySummaryOptions(),
    staleTime: 5 * 60_000,
    retry: false,
  })
  return new Map(
    (summaries.data ?? []).map((item) => [item.asset_id, item.summary]),
  )
}

/** Compact counts (critical, high) for a table cell. */
export function VulnerabilityCounts({
  summary,
}: {
  summary?: VulnerabilitySummary
}) {
  if (!summary) return <span className="text-muted-foreground">—</span>
  const critical = summary.critical ?? 0
  const high = summary.high ?? 0
  if (!critical && !high)
    return (
      <span className="text-muted-foreground" title={`${summary.total} total`}>
        {summary.total ? "none critical" : "none"}
      </span>
    )
  return (
    <div
      className="flex gap-1"
      title={`${summary.total} vulnerabilities in total`}
    >
      {critical > 0 && <Badge variant="danger">{critical} critical</Badge>}
      {high > 0 && <Badge variant="warning">{high} high</Badge>}
    </div>
  )
}

function Card({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className={cardVariants({ className: "space-y-3 p-4" })}>
      <h2 className="font-medium">{title}</h2>
      {children}
    </section>
  )
}

function ErrorText({ error }: { error: unknown }) {
  return <p className="text-sm text-destructive">{getErrorMessage(error)}</p>
}

function Vulnerabilities({ linkId }: { linkId: string }) {
  const [severity, setSeverity] = useState<Severity | undefined>()
  const [text, setText] = useState("")
  const q = useDebounced(text.trim())
  const found = useQuery({
    ...assetsHostVulnerabilitiesOptions({
      path: { link_id: linkId },
      query: { severity, q: q || undefined, limit: 100 },
    }),
    placeholderData: (previous) => previous,
    retry: false,
  })
  const summary = found.data?.summary
  const items = found.data?.items ?? []
  return (
    <Card title="Vulnerabilities">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant={severity ? "outline" : "secondary"}
          onClick={() => setSeverity(undefined)}
        >
          All {summary ? `(${summary.total})` : ""}
        </Button>
        {SEVERITIES.map(([key, label]) =>
          summary?.[key] ? (
            <Button
              key={key}
              size="sm"
              variant={severity === key ? "secondary" : "outline"}
              aria-pressed={severity === key}
              onClick={() => setSeverity(severity === key ? undefined : key)}
            >
              {label} ({summary[key]})
            </Button>
          ) : null,
        )}
        <Input
          type="search"
          aria-label="Search vulnerabilities"
          placeholder="CVE or package"
          className="ml-auto w-56"
          value={text}
          maxLength={128}
          onChange={(event) => setText(event.target.value)}
        />
      </div>
      {found.isError && <ErrorText error={found.error} />}
      {found.isPending && (
        <p className="text-sm text-muted-foreground">Loading…</p>
      )}
      {found.isSuccess && !items.length && (
        <p className="text-sm text-muted-foreground">
          {summary?.total ? "Nothing matches." : "No known vulnerabilities."}
        </p>
      )}
      {items.length > 0 && (
        <>
          <div className="max-h-[32rem] overflow-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Severity</TableHead>
                  <TableHead>CVE</TableHead>
                  <TableHead>Score</TableHead>
                  <TableHead>Package</TableHead>
                  <TableHead>Affected</TableHead>
                  <TableHead>Published</TableHead>
                  <TableHead>Detected</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((item) => (
                  <TableRow key={`${item.id}-${item.package}-${item.version}`}>
                    <TableCell>
                      <Badge variant={variantOf(item.severity)}>
                        {item.severity ?? "not rated"}
                      </Badge>
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      {item.url ? (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noreferrer"
                          title={item.description ?? undefined}
                          className="inline-flex items-center gap-1 underline-offset-4 hover:underline"
                        >
                          {item.id}
                          <ExternalLink className="size-3" aria-hidden="true" />
                        </a>
                      ) : (
                        <span title={item.description ?? undefined}>
                          {item.id}
                        </span>
                      )}
                    </TableCell>
                    <TableCell className="tabular-nums">
                      {item.score ?? "—"}
                    </TableCell>
                    <TableCell>
                      {item.package}
                      {item.version && (
                        <div className="text-xs text-muted-foreground">
                          {item.version}
                        </div>
                      )}
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">
                      {item.condition ?? "—"}
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      {day(item.published_at)}
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      {day(item.detected_at)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <Shown count={items.length} total={found.data?.total ?? 0} />
        </>
      )}
    </Card>
  )
}

function Shown({ count, total }: { count: number; total: number }) {
  return (
    <p className="text-xs text-muted-foreground">
      {count < total
        ? `Showing ${count} of ${total}; search to narrow down.`
        : `${total} shown.`}
    </p>
  )
}

const cell = (value: InventoryRows["rows"][number][string]) => {
  if (value === null || value === undefined || value === "") return "—"
  if (typeof value === "boolean") return value ? "yes" : "no"
  if (typeof value === "string" && /^\d{4}-\d\d-\d\dT/.test(value))
    return new Date(value).toLocaleString()
  return String(value)
}

function InventoryList({
  linkId,
  lists,
}: {
  linkId: string
  lists: { key: string; label: string }[]
}) {
  const [kind, setKind] = useState(lists[0]?.key ?? "")
  const [text, setText] = useState("")
  const q = useDebounced(text.trim())
  const found = useQuery({
    ...assetsHostInventoryListOptions({
      path: { link_id: linkId, kind },
      query: { q: q || undefined, limit: 200 },
    }),
    enabled: Boolean(kind),
    placeholderData: (previous) => previous,
    retry: false,
  })
  const data = found.data
  return (
    <Card title="Inventory">
      <div className="flex flex-wrap items-end gap-2">
        <div className="space-y-1">
          <Label htmlFor="host-inventory-list">List</Label>
          <NativeSelect
            id="host-inventory-list"
            value={kind}
            onChange={(event) => {
              setKind(event.target.value)
              setText("")
            }}
          >
            {lists.map((item) => (
              <option key={item.key} value={item.key}>
                {item.label}
              </option>
            ))}
          </NativeSelect>
        </div>
        <Input
          type="search"
          aria-label="Search the list"
          placeholder="Name"
          className="ml-auto w-56"
          value={text}
          maxLength={128}
          onChange={(event) => setText(event.target.value)}
        />
      </div>
      {found.isError && <ErrorText error={found.error} />}
      {found.isPending && (
        <p className="text-sm text-muted-foreground">Loading…</p>
      )}
      {data && !data.rows.length && (
        <p className="text-sm text-muted-foreground">Nothing found.</p>
      )}
      {data && data.rows.length > 0 && (
        <>
          <div className="max-h-[32rem] overflow-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  {data.columns.map((column) => (
                    <TableHead key={column.key}>{column.label}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.rows.map((row, index) => (
                  // Rows have no id of their own.
                  <TableRow key={index}>
                    {data.columns.map((column) => (
                      <TableCell key={column.key} className="max-w-md truncate">
                        {cell(row[column.key])}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <Shown count={data.rows.length} total={data.total} />
        </>
      )}
    </Card>
  )
}

/**
 * Software, ports, processes and vulnerabilities of the hosts linked to an
 * asset, read live from the source (Wazuh); with two hosts (dual boot) one
 * is chosen.
 */
export function HostInventory({ links }: { links: ExternalLinkPublic[] }) {
  const hosts = hostLinks(links)
  const [chosen, setChosen] = useState("")
  const host = hosts.find((item) => item.id === chosen) ?? hosts[0]
  const overview = useQuery({
    ...assetsHostInventoryOverviewOptions({
      path: { link_id: host?.id ?? "" },
    }),
    enabled: Boolean(host),
    retry: false,
  })
  if (!host) return null
  return (
    <div className="space-y-4">
      {hosts.length > 1 && (
        <div className="max-w-sm space-y-1">
          <Label htmlFor="host-inventory-host">Host</Label>
          <NativeSelect
            id="host-inventory-host"
            value={host.id}
            onChange={(event) => setChosen(event.target.value)}
          >
            {hosts.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label} {item.name}
              </option>
            ))}
          </NativeSelect>
        </div>
      )}
      {overview.isError && <ErrorText error={overview.error} />}
      <Vulnerabilities key={`v-${host.id}`} linkId={host.id} />
      {overview.data && (
        <InventoryList
          key={`i-${host.id}`}
          linkId={host.id}
          lists={overview.data.lists}
        />
      )}
    </div>
  )
}
