import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { CalendarClock } from "lucide-react"
import { useState } from "react"
import type { ScheduleBlock, ScheduleLane } from "@/client"
import { productionScheduleOptions } from "@/client/@tanstack/react-query.gen"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { Disclosure } from "@/components/Common/Disclosure"
import { EmptyState } from "@/components/Common/EmptyState"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { useTheme } from "@/components/theme-provider"
import { Badge } from "@/components/ui/badge"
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
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import useAuth from "@/hooks/useAuth"
import { formatTimestamp } from "@/utils"

export const Route = createFileRoute("/_layout/schedule")({
  staticData: { breadcrumb: "Schedule" },
  component: SchedulePage,
  head: () => ({ meta: [{ title: "Schedule" }] }),
})

/* Categorical palette, validated for CVD separation in both modes (dataviz
 * reference instance). Projects take slots in priority order; the ninth and
 * later share a neutral "other" color. Identity is also given by labels,
 * legend and the table view, never by color alone. */
const PALETTE = {
  light: [
    "#2a78d6",
    "#eb6834",
    "#1baf7a",
    "#eda100",
    "#e87ba4",
    "#008300",
    "#6250d6",
    "#e34948",
  ],
  dark: [
    "#3987e5",
    "#d95926",
    "#199e70",
    "#c98500",
    "#d55181",
    "#008300",
    "#9085e9",
    "#e66767",
  ],
}
const OTHER = "#8a8a85"
const REFRESH_SECONDS = 60
const horizons = [
  [24, "24 hours"],
  [48, "48 hours"],
  [168, "7 days"],
] as const
const kinds: Record<string, string> = {
  current: "Printing now",
  operator: "Operator step",
  projected: "Projected",
}
const lanes: Record<string, string> = {
  free: "Free",
  busy: "Busy",
  blocked: "Blocked",
  unavailable: "Unavailable",
}

const time = (value: string) =>
  new Date(value).toLocaleString(undefined, {
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
  })

function SchedulePage() {
  const { can } = useAuth()
  const { resolvedTheme } = useTheme()
  const [hours, setHours] = useState(48)
  const schedule = useQuery({
    ...productionScheduleOptions({ query: { hours } }),
    enabled: can("printers:read"),
    refetchInterval: REFRESH_SECONDS * 1000,
  })
  if (!can("printers:read"))
    return <p>You do not have permission to view the schedule.</p>
  const data = schedule.data
  const palette = PALETTE[resolvedTheme]
  const colors = new Map(
    data?.projects.map((project, index) => [
      project.id,
      palette[index] ?? OTHER,
    ]),
  )
  const start = data ? Date.parse(data.generated_at) : 0
  const span = data ? Date.parse(data.horizon_end) - start : 1
  const position = (value: string) =>
    Math.min(100, Math.max(0, ((Date.parse(value) - start) / span) * 100))
  const tickHours = hours <= 24 ? 3 : hours <= 48 ? 6 : 24
  const ticks = data
    ? Array.from({ length: Math.floor(hours / tickHours) + 1 }, (_, index) => {
        const first = new Date(start)
        first.setMinutes(0, 0, 0)
        first.setHours(
          Math.ceil(first.getHours() / tickHours) * tickHours +
            index * tickHours,
        )
        return first
      }).filter((tick) => tick.getTime() <= start + span)
    : []
  const blocks = data?.printers.flatMap((lane) =>
    lane.blocks.map((block) => ({ lane, block })),
  )
  return (
    <div className="space-y-6">
      <PageHeader
        title="Schedule"
        description="What printers are expected to print next. A prediction from the dispatch rules; nothing here is reserved."
      />
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-2">
          <Label htmlFor="schedule-horizon">Horizon</Label>
          <NativeSelect
            id="schedule-horizon"
            value={hours}
            onChange={(event) => setHours(Number(event.target.value))}
          >
            {horizons.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </div>
      </div>
      <LiveFeedback
        updatedAt={schedule.dataUpdatedAt}
        fetching={schedule.isFetching}
        error={schedule.isError}
        interval={REFRESH_SECONDS}
      />
      <QueryState
        pending={schedule.isPending}
        error={schedule.isError}
        loadingMessage="Projecting schedule…"
        errorMessage="Unable to project the schedule."
        onRetry={() => void schedule.refetch()}
      />
      {data && (
        <>
          <p className="text-sm text-muted-foreground">
            Assumes {data.assumptions.changeover_minutes} minutes operator
            changeover between plates
            {data.assumptions.staffed_hours
              ? `, confirmations only during ${data.assumptions.staffed_hours} (${data.assumptions.timezone})`
              : ""}
            , and {data.assumptions.default_print_minutes} minutes for files
            without a slicer estimate. Only active projects with automatic
            dispatch are projected.
          </p>
          {data.printers.length === 0 ? (
            <EmptyState
              icon={CalendarClock}
              title="No active printers"
              description="Printers appear here once they are active."
            />
          ) : (
            <section
              aria-label="Printer timeline"
              className="overflow-x-auto rounded-md border"
            >
              <div className="min-w-[48rem]">
                <div className="flex border-b text-xs text-muted-foreground">
                  <div className="w-44 shrink-0 p-2">Printer</div>
                  <div className="relative h-8 flex-1">
                    {ticks.map((tick) => (
                      <span
                        key={tick.getTime()}
                        className="absolute top-2 -translate-x-1/2 whitespace-nowrap"
                        style={{ left: `${position(tick.toISOString())}%` }}
                      >
                        {tick.toLocaleString(undefined, {
                          weekday: hours > 24 ? "short" : undefined,
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </span>
                    ))}
                  </div>
                </div>
                {data.printers.map((lane) => (
                  <Lane
                    key={lane.id}
                    lane={lane}
                    ticks={ticks}
                    position={position}
                    colors={colors}
                  />
                ))}
              </div>
            </section>
          )}
          <section
            aria-label="Legend"
            className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm"
          >
            {data.projects.map((project) => (
              <span key={project.id} className="inline-flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="inline-block h-1 w-4 rounded-full"
                  style={{ backgroundColor: colors.get(project.id) }}
                />
                {project.name}
              </span>
            ))}
            <span className="inline-flex items-center gap-2 text-muted-foreground">
              <span
                aria-hidden="true"
                className="inline-block h-3 w-4 rounded-sm border border-dashed"
              />
              Projected
            </span>
            <span className="inline-flex items-center gap-2 text-muted-foreground">
              <span
                aria-hidden="true"
                className="inline-block h-3 w-4 rounded-sm border bg-[repeating-linear-gradient(135deg,transparent_0_3px,var(--color-border)_3px_5px)]"
              />
              Operator step
            </span>
          </section>
          <section aria-label="Project completion" className="space-y-2">
            <h2 className="font-semibold">Projected completion</h2>
            {data.projects.length === 0 && (
              <p className="text-sm text-muted-foreground">
                No active projects with automatic dispatch.
              </p>
            )}
            <ul className="space-y-1 text-sm">
              {data.projects.map((project) => (
                <li key={project.id} className="flex flex-wrap gap-2">
                  <Link
                    to="/projects/$projectId"
                    params={{ projectId: project.id }}
                    className="font-medium hover:underline"
                  >
                    {project.name}
                  </Link>
                  <span className="text-muted-foreground">
                    {project.finish_at
                      ? `finishes ${formatTimestamp(project.finish_at)}`
                      : project.remaining_qty
                        ? `${project.remaining_qty} parts not scheduled within the horizon`
                        : "nothing to print"}
                  </span>
                </li>
              ))}
            </ul>
          </section>
          <Disclosure bordered summary="Show as table">
            <Table className="mt-3">
              <TableHeader>
                <TableRow>
                  <TableHead>Printer</TableHead>
                  <TableHead>Kind</TableHead>
                  <TableHead>Project / part</TableHead>
                  <TableHead>File</TableHead>
                  <TableHead>Start</TableHead>
                  <TableHead>End</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {blocks?.map(({ lane, block }) => (
                  <TableRow key={`${lane.id}-${block.start}-${block.kind}`}>
                    <TableCell>{lane.name}</TableCell>
                    <TableCell>{kinds[block.kind] ?? block.kind}</TableCell>
                    <TableCell>
                      {[block.project_name, block.part_name]
                        .filter(Boolean)
                        .join(" · ") || "—"}
                    </TableCell>
                    <TableCell>{block.filename ?? "—"}</TableCell>
                    <TableCell>{time(block.start)}</TableCell>
                    <TableCell>{time(block.end)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Disclosure>
        </>
      )}
    </div>
  )
}

function Lane({
  lane,
  ticks,
  position,
  colors,
}: {
  lane: ScheduleLane
  ticks: Date[]
  position: (value: string) => number
  colors: Map<string, string>
}) {
  return (
    <div className="flex border-b last:border-b-0">
      <div className="w-44 shrink-0 space-y-1 p-2">
        <Link
          to="/printer-dashboard/$printerId"
          params={{ printerId: lane.id }}
          className="block truncate text-sm font-medium hover:underline"
        >
          {lane.name}
        </Link>
        <div className="flex flex-wrap items-center gap-1">
          <Badge
            variant={
              lane.status === "blocked"
                ? "warning"
                : lane.status === "unavailable"
                  ? "secondary"
                  : "outline"
            }
          >
            {lanes[lane.status] ?? lane.status}
          </Badge>
          {lane.reason && (
            <span
              className="truncate text-xs text-muted-foreground"
              title={lane.reason}
            >
              {lane.reason}
            </span>
          )}
        </div>
      </div>
      <div
        className={`relative min-h-14 flex-1 ${lane.status === "unavailable" ? "bg-[repeating-linear-gradient(135deg,transparent_0_6px,var(--color-muted)_6px_8px)]" : ""}`}
      >
        {ticks.map((tick) => (
          <span
            key={tick.getTime()}
            aria-hidden="true"
            className="absolute inset-y-0 border-l border-border/50"
            style={{ left: `${position(tick.toISOString())}%` }}
          />
        ))}
        {lane.blocks.map((block) => (
          <Block
            key={`${block.start}-${block.kind}`}
            block={block}
            left={position(block.start)}
            width={position(block.end) - position(block.start)}
            color={block.project_id ? colors.get(block.project_id) : undefined}
          />
        ))}
      </div>
    </div>
  )
}

function Block({
  block,
  left,
  width,
  color,
}: {
  block: ScheduleBlock
  left: number
  width: number
  color?: string
}) {
  if (width <= 0) return null
  const label =
    block.kind === "operator"
      ? "Operator"
      : (block.part_name ?? block.filename ?? "Printing")
  return (
    <Tooltip delayDuration={150}>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={`${kinds[block.kind]}: ${[block.project_name, block.part_name, block.filename].filter(Boolean).join(", ")}, ${time(block.start)} to ${time(block.end)}`}
          className={`absolute top-2 bottom-2 overflow-hidden rounded-sm border bg-card text-left text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring ${block.kind === "projected" ? "border-dashed" : ""} ${block.kind === "operator" ? "bg-[repeating-linear-gradient(135deg,transparent_0_3px,var(--color-border)_3px_5px)]" : ""}`}
          style={{
            left: `${left}%`,
            width: `calc(${width}% - 2px)`,
            borderTop: color ? `4px solid ${color}` : undefined,
          }}
        >
          <span className="block truncate px-1.5 pt-0.5 text-foreground">
            {label}
          </span>
        </button>
      </TooltipTrigger>
      <TooltipContent>
        <div className="space-y-0.5">
          <div className="font-medium">{kinds[block.kind]}</div>
          {block.project_name && (
            <div>
              {block.project_name} · {block.part_name}
            </div>
          )}
          {block.filename && <div>{block.filename}</div>}
          <div>
            {time(block.start)} – {time(block.end)}
          </div>
        </div>
      </TooltipContent>
    </Tooltip>
  )
}
