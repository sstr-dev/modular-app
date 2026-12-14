import { skipToken, useQuery } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { ArrowLeft } from "lucide-react"
import { AssetLinkButton } from "@/components/Assets/Links"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { Status } from "@/components/Printers/Details/PrinterStatus"
import type { Overview } from "@/components/Printers/Details/shared"
import { PrinterActions } from "@/components/Printers/PrinterActions"
import { PrinterDetails } from "@/components/Printers/PrinterDetails"
import { DispatchList } from "@/components/Production/Dispatches"
import { cardVariants } from "@/components/ui/card"
import useAuth from "@/hooks/useAuth"
import { usePrinterEnergy } from "@/hooks/usePrinterEnergy"
import { usePrinterOverview } from "@/hooks/usePrinterOverview"

export const Route = createFileRoute("/_layout/printer-dashboard_/$printerId")({
  staticData: {
    breadcrumb: <PrinterBreadcrumb />,
    breadcrumbParent: { label: "Printers", to: "/printer-dashboard" },
  },
  validateSearch: (search: Record<string, unknown>): { tab?: string } =>
    typeof search.tab === "string" ? { tab: search.tab } : {},
  component: PrinterDetailPage,
  head: () => ({ meta: [{ title: "Printer details" }] }),
})
function PrinterBreadcrumb() {
  const { printerId } = Route.useParams()
  const { user, can } = useAuth()
  const { data } = useQuery<Overview>({
    queryKey: [
      "printer-dashboard",
      user?.id,
      0,
      "",
      can("printers:details"),
      printerId,
      false,
    ],
    queryFn: skipToken,
    enabled: false,
  })
  const name =
    can("printers:read") && can("printers:details")
      ? data?.data.find((printer) => printer.id === printerId)?.name
      : undefined
  return <>{name ?? "Printer details"}</>
}

function PrinterDetailPage() {
  const { printerId } = Route.useParams()
  const { tab } = Route.useSearch()
  const { user, can } = useAuth()
  const { overview, connected } = usePrinterOverview(0, "", printerId)
  const energy = usePrinterEnergy()
  if (!can("printers:read") || !can("printers:details"))
    return <p>You do not have permission to view printer details.</p>
  const printer = overview.data?.data[0]
  const unavailable =
    overview.isError || overview.data?.live_available === false
  return (
    <div className="space-y-6">
      <Link
        to="/printer-dashboard"
        className="inline-flex items-center gap-2 text-sm hover:underline"
      >
        <ArrowLeft className="size-4" />
        Back to printers
      </Link>
      <PageHeader
        title={printer?.name ?? "Printer details"}
        description="Printer information and latest reported state."
        actions={
          printer && (
            <AssetLinkButton
              objectType="printer"
              objectId={printer.id}
              name={printer.name}
            />
          )
        }
      />
      <LiveFeedback
        updatedAt={overview.dataUpdatedAt}
        fetching={overview.isFetching}
        error={unavailable}
        interval={connected ? 15 : 5}
        live={connected ? "live" : "reconnecting"}
      />
      <QueryState
        pending={overview.isPending}
        error={overview.isError}
        loadingMessage="Loading printer…"
        errorMessage="Unable to load printer."
        onRetry={() => void overview.refetch()}
      />
      {overview.data && !printer && <p>This printer no longer exists.</p>}
      {printer && user && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Status
              printer={printer}
              unavailable={unavailable}
              energy={energy.get(printer.id)}
            />
            {can("printers:operate") && <PrinterActions printer={printer} />}
          </div>
          <DispatchList
            title="Production plate"
            printerId={printer.id}
            activeOnly
          />
          <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              [
                "Connection",
                unavailable ? "Live data unavailable" : printer.connection,
              ],
              ["File", printer.filename || "No current file"],
              [
                "Progress",
                printer.progress == null
                  ? "—"
                  : `${(printer.progress * 100).toFixed(1)}%`,
              ],
              ["Active tool", printer.active_tool || "—"],
            ].map(([label, value]) => (
              <div
                key={label}
                className={cardVariants({ className: "min-w-0 space-y-2 p-4" })}
              >
                <dt className="text-xs uppercase tracking-wider text-muted-foreground">
                  {label}
                </dt>
                <dd className="truncate font-mono text-sm" title={value}>
                  {value}
                </dd>
              </div>
            ))}
          </dl>
          <PrinterDetails
            key={printer.id}
            printer={printer}
            userId={user.id}
            initialTab={tab}
          />
        </>
      )}
    </div>
  )
}
