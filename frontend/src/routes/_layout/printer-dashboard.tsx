import { createFileRoute, Link } from "@tanstack/react-router"
import { Printer as PrinterIcon, RefreshCw } from "lucide-react"
import { useState } from "react"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { PageHeader } from "@/components/Common/PageHeader"
import {
  Progress,
  Readings,
  Status,
} from "@/components/Printers/PrinterDetails"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import useAuth from "@/hooks/useAuth"
import { usePrinterOverview } from "@/hooks/usePrinterOverview"
import { formatTimestamp } from "@/utils"
export const Route = createFileRoute("/_layout/printer-dashboard")({
  staticData: { breadcrumb: "Printers" },
  component: PrinterDashboard,
  head: () => ({ meta: [{ title: "Printers" }] }),
})
function PrinterDashboard() {
  const { can } = useAuth()
  const canRead = can("printers:read")
  const canDetails = can("printers:details")
  const [page, setPage] = useState(0)
  const [group, setGroup] = useState("")
  const { overview, connected } = usePrinterOverview(page, group)
  const unavailable =
    overview.isError || overview.data?.live_available === false
  if (!canRead) return <p>You do not have permission to view printers.</p>
  return (
    <div className="space-y-6">
      <PageHeader
        title="Printers"
        description="Your printers, current jobs and temperatures."
      />
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-2">
          <Label htmlFor="printer-group">Filter by group</Label>
          <Input
            id="printer-group"
            value={group}
            placeholder="All groups"
            onChange={(event) => {
              setGroup(event.target.value)
              setPage(0)
            }}
          />
        </div>
        <Button
          variant="outline"
          disabled={overview.isFetching}
          onClick={() => void overview.refetch()}
        >
          <RefreshCw aria-hidden="true" />
          Refresh
        </Button>
      </div>
      <LiveFeedback
        updatedAt={overview.dataUpdatedAt}
        fetching={overview.isFetching}
        error={unavailable}
        interval={connected ? 15 : 5}
        live={connected ? "live" : "reconnecting"}
      />
      {overview.isPending && <p role="status">Loading printers…</p>}
      {unavailable && (
        <p role="alert" className="text-sm text-destructive">
          Live printer data is unavailable. Displayed readings may be outdated.
        </p>
      )}
      {overview.data?.data.length === 0 && (
        <p className="text-muted-foreground">
          No printers found{group ? " in this group" : ""}.
        </p>
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {overview.data?.data.map((item) => (
          <Link
            key={item.id}
            to="/printer-dashboard/$printerId"
            params={{ printerId: item.id }}
            aria-label={`View ${item.name}`}
            disabled={!canDetails}
            className="space-y-4 rounded-xl border bg-card p-5 text-left shadow-sm transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <div className="flex items-center gap-3">
              <PrinterIcon
                className="size-8 shrink-0 text-muted-foreground"
                aria-hidden="true"
              />
              <div className="min-w-0">
                <h2 className="truncate text-lg font-semibold">{item.name}</h2>
                <p className="truncate text-sm text-muted-foreground">
                  {[item.model || item.detected_model, item.group]
                    .filter(Boolean)
                    .join(" · ") || "Printer"}
                </p>
              </div>
            </div>
            <Status printer={item} unavailable={unavailable} />
            <p className="truncate text-sm" title={item.filename ?? undefined}>
              {item.filename || "No current file"}
            </p>
            <Progress printer={item} />
            <Readings printer={item} />
            <p className="text-xs text-muted-foreground">
              Last update:{" "}
              {item.observed_at
                ? formatTimestamp(item.observed_at)
                : "Not received yet"}
            </p>
          </Link>
        ))}
      </div>
      {overview.data && overview.data.count > 24 && (
        <div className="flex items-center justify-between gap-3">
          <Button
            variant="outline"
            disabled={page === 0}
            onClick={() => {
              setPage(page - 1)
            }}
          >
            Previous
          </Button>
          <span className="text-sm">
            Page {page + 1} · {overview.data.count} printers
          </span>
          <Button
            variant="outline"
            disabled={(page + 1) * 24 >= overview.data.count}
            onClick={() => {
              setPage(page + 1)
            }}
          >
            Next
          </Button>
        </div>
      )}
    </div>
  )
}
