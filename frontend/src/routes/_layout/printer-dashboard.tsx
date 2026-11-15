import { createFileRoute, Link } from "@tanstack/react-router"
import { Printer, Printer as PrinterIcon, RefreshCw } from "lucide-react"
import { useState } from "react"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { EmptyState } from "@/components/Common/EmptyState"
import { WarningNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { Pager } from "@/components/Common/Pager"
import { LoadingState } from "@/components/Common/QueryState"
import { CameraFrame } from "@/components/Printers/Camera/PrinterCamera"
import { PowerReading } from "@/components/Printers/Costs/format"
import {
  isPoweredOff,
  Progress,
  Readings,
  Status,
} from "@/components/Printers/Details/PrinterStatus"
import { LoadedFilament } from "@/components/Printers/Filament/Filament"
import { GroupSelect } from "@/components/Printers/Groups"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import useAuth from "@/hooks/useAuth"
import { usePrinterEnergy } from "@/hooks/usePrinterEnergy"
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
  const [showInactive, setShowInactive] = useState(false)
  const { overview, connected } = usePrinterOverview(
    page,
    group,
    undefined,
    showInactive,
  )
  const energy = usePrinterEnergy()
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
          <GroupSelect
            id="printer-group"
            value={group}
            onChange={(next) => {
              setGroup(next)
              setPage(0)
            }}
          />
        </div>
        <div className="flex h-9 items-center gap-2">
          <Checkbox
            id="printer-show-inactive"
            checked={showInactive}
            onCheckedChange={(value) => {
              setShowInactive(value === true)
              setPage(0)
            }}
          />
          <Label htmlFor="printer-show-inactive">Show decommissioned</Label>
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
      {overview.isPending && (
        <LoadingState message="Loading printers…" shape="cards" rows={6} />
      )}
      {unavailable && (
        <WarningNotice>
          Live printer data is unavailable. Displayed readings may be outdated.
        </WarningNotice>
      )}
      {overview.data?.data.length === 0 && (
        <EmptyState
          icon={Printer}
          title={group ? "No printers in this group" : "No printers found"}
          description={
            group
              ? "Try another group or clear the filter."
              : "Printers appear here once an administrator adds them."
          }
        />
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {overview.data?.data.map((item) => (
          <Link
            key={item.id}
            to="/printer-dashboard/$printerId"
            params={{ printerId: item.id }}
            aria-label={`View ${item.name}`}
            disabled={!canDetails}
            className={cardVariants({
              interactive: true,
              className: `space-y-4 p-5 text-left hover:border-primary ${item.is_active ? "" : "opacity-60"}`,
            })}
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
            <Status
              printer={item}
              unavailable={unavailable}
              energy={energy.get(item.id)}
            />
            {item.cameras[0] && !isPoweredOff(item, energy.get(item.id)) && (
              <CameraFrame
                printer={item}
                camera={item.cameras[0]}
                mode="snapshot"
                compact
              />
            )}
            <p className="truncate text-sm" title={item.filename ?? undefined}>
              {item.filename || "No current file"}
            </p>
            <LoadedFilament printer={item} />
            <Progress printer={item} />
            <Readings printer={item} />
            <PowerReading energy={energy.get(item.id)} />
            <p className="text-xs text-muted-foreground">
              Last update:{" "}
              {item.observed_at
                ? formatTimestamp(item.observed_at)
                : "Not received yet"}
            </p>
          </Link>
        ))}
      </div>
      {overview.data && (
        <Pager
          page={page}
          onPageChange={setPage}
          count={overview.data.count}
          pageSize={24}
          noun="printers"
          hideWhenSinglePage
        />
      )}
    </div>
  )
}
