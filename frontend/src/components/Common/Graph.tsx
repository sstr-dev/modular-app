import "@xyflow/react/dist/style.css"
import {
  Background,
  type Connection,
  Controls,
  type Edge,
  getNodesBounds,
  getViewportForBounds,
  Handle,
  MarkerType,
  MiniMap,
  type Node,
  type NodeProps,
  Panel,
  Position,
  ReactFlow,
  useNodesState,
  useReactFlow,
} from "@xyflow/react"
import { toPng, toSvg } from "html-to-image"
import {
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  type LucideIcon,
} from "lucide-react"
import { type ReactNode, useEffect, useId, useMemo, useState } from "react"
import { downloadBlob } from "@/components/Common/CsvExportButton"
import useCustomToast from "@/hooks/useCustomToast"
import { cn } from "@/lib/utils"
import { useGraphLayout } from "./graphLayout"

/** Highlight of a node: the selected one, strongly/weakly affected, faded. */
export type GraphTone = "focus" | "strong" | "weak" | "dim"
export type GraphStatus = "ok" | "warn" | "off" | "unknown"

export type GraphNode = {
  id: string
  label: string
  /** Second line, e.g. kind or type. */
  sublabel?: string
  icon?: LucideIcon
  /** Small trailing element, e.g. a status badge. */
  badge?: ReactNode
  /** Visual group, e.g. "location" or "asset" (border style). */
  variant?: "default" | "muted"
  tone?: GraphTone
  /** Colour of the left border (CSS colour or variable), e.g. per kind. */
  accent?: string
  /** Small status dot. */
  status?: GraphStatus
  /** Drawn inside this node (a group), e.g. a service inside its host. */
  parentId?: string
}

/** `source` contains, carries or depends on `target` (drawn top to bottom). */
export type GraphEdge = {
  source: string
  target: string
  label?: string
  /** Stable id (e.g. of the relation) for `onEdgeClick`. */
  id?: string
  dashed?: boolean
  tone?: "strong" | "dim"
  /** Line colour (CSS colour or variable), e.g. per relation kind. */
  color?: string
}

/** Entry of the legend; with `onToggle` it is a button showing/hiding it. */
export type GraphLegendItem = {
  label: string
  color: string
  dashed?: boolean
  active?: boolean
  onToggle?: () => void
}

type Data = GraphNode & {
  connectable: boolean
  /** Groups: number of members and whether they are hidden. */
  members?: number
  collapsed?: boolean
  onToggle?: () => void
} & Record<string, unknown>
type FlowNode = Node<Data, "item" | "group">

const WIDTH = 210
const HEIGHT = 72
const GAP_X = 24
const GAP_Y = 56
const GROUP_HEADER = 48
const GROUP_PAD = 16
/** Items per row inside a group before wrapping. */
const GROUP_ROW = 4

const tones: Record<GraphTone, string> = {
  focus: "ring-2 ring-primary ring-offset-2 ring-offset-background",
  strong: "border-destructive bg-destructive/10",
  weak: "border-warning bg-warning/10",
  dim: "opacity-40",
}
const statusDot: Record<GraphStatus, string> = {
  ok: "bg-success",
  warn: "bg-warning",
  off: "bg-muted-foreground/50",
  unknown: "border border-muted-foreground bg-transparent",
}
const statusText: Record<GraphStatus, string> = {
  ok: "active",
  warn: "needs attention",
  off: "retired",
  unknown: "not in use",
}

function handleClass(connectable: boolean) {
  return connectable ? "!size-2.5 !border-background !bg-primary" : "opacity-0"
}

function NodeTitle({ data }: { data: Data }) {
  const Icon = data.icon
  return (
    <>
      {Icon && <Icon className="size-4 shrink-0 text-muted-foreground" />}
      <div className="min-w-0 flex-1">
        <div
          className="line-clamp-2 break-words text-sm font-medium leading-tight"
          title={data.label}
        >
          {data.label}
        </div>
        {data.sublabel && (
          <div className="truncate text-xs text-muted-foreground">
            {data.sublabel}
          </div>
        )}
      </div>
      {data.status && (
        <span
          className={cn("size-2 shrink-0 rounded-full", statusDot[data.status])}
          role="img"
          aria-label={statusText[data.status]}
          title={statusText[data.status]}
        />
      )}
      {data.badge}
    </>
  )
}

function ItemNode({ data }: NodeProps<FlowNode>) {
  return (
    <div
      className={cn(
        "flex items-center gap-2 rounded-md border bg-card px-3 py-2 text-card-foreground shadow-xs transition-opacity",
        data.variant === "muted" && "border-dashed bg-muted/40",
        data.tone && tones[data.tone],
      )}
      style={{
        width: WIDTH,
        height: HEIGHT,
        ...(data.accent ? { borderLeft: `4px solid ${data.accent}` } : {}),
      }}
    >
      <Handle
        type="target"
        position={Position.Top}
        className={handleClass(data.connectable)}
      />
      <NodeTitle data={data} />
      {data.members != null && <GroupToggle data={data} />}
      <Handle
        type="source"
        position={Position.Bottom}
        className={handleClass(data.connectable)}
      />
    </div>
  )
}

function GroupToggle({ data }: { data: Data }) {
  const Chevron = data.collapsed ? ChevronRight : ChevronDown
  return (
    <button
      type="button"
      className="nodrag flex shrink-0 items-center gap-0.5 rounded px-1 text-xs text-muted-foreground hover:bg-muted"
      aria-expanded={!data.collapsed}
      aria-label={`${data.collapsed ? "Show" : "Hide"} the ${data.members} items on ${data.label}`}
      onClick={(event) => {
        event.stopPropagation()
        data.onToggle?.()
      }}
    >
      {data.members}
      <Chevron className="size-3" />
    </button>
  )
}

/** Expanded group: header like a node, members drawn inside the frame. */
function GroupNode({ data, width, height }: NodeProps<FlowNode>) {
  return (
    <div
      className={cn(
        "rounded-lg border-2 border-dashed bg-muted/20 text-card-foreground transition-opacity",
        data.tone && tones[data.tone],
      )}
      style={{ width, height }}
    >
      <Handle
        type="target"
        position={Position.Top}
        className={handleClass(data.connectable)}
      />
      <div
        className="flex items-center gap-2 rounded-t-md border-b bg-card px-3 py-2"
        style={{
          height: GROUP_HEADER - 8,
          ...(data.accent ? { borderLeft: `4px solid ${data.accent}` } : {}),
        }}
      >
        <NodeTitle data={data} />
        <GroupToggle data={data} />
      </div>
      <Handle
        type="source"
        position={Position.Bottom}
        className={handleClass(data.connectable)}
      />
    </div>
  )
}

const nodeTypes = { item: ItemNode, group: GroupNode }

type Positions = Map<string, { x: number; y: number }>
type Size = { w: number; h: number }

/**
 * Tidy top-down tree layout: leaves get consecutive slots, parents sit
 * centred above their children. Nodes with several parents are placed under
 * the first one; cycles are broken (each node is placed once).
 */
export function layoutTree(nodes: GraphNode[], edges: GraphEdge[]): Positions {
  const known = new Set(nodes.map((node) => node.id))
  const children = new Map<string, string[]>()
  const hasParent = new Set<string>()
  for (const edge of edges) {
    if (!known.has(edge.source) || !known.has(edge.target)) continue
    if (hasParent.has(edge.target)) continue
    hasParent.add(edge.target)
    children.set(edge.source, [
      ...(children.get(edge.source) ?? []),
      edge.target,
    ])
  }
  const positions: Positions = new Map()
  let slot = 0
  const place = (id: string, depth: number): number => {
    if (positions.has(id)) return positions.get(id)?.x ?? 0
    positions.set(id, { x: 0, y: depth * (HEIGHT + GAP_Y) })
    const xs = (children.get(id) ?? [])
      .filter((child) => !positions.has(child))
      .map((child) => place(child, depth + 1))
    const x = xs.length
      ? (Math.min(...xs) + Math.max(...xs)) / 2
      : slot++ * (WIDTH + GAP_X)
    positions.set(id, { x, y: depth * (HEIGHT + GAP_Y) })
    return x
  }
  for (const node of nodes) if (!hasParent.has(node.id)) place(node.id, 0)
  // Nodes only reachable through a cycle.
  for (const node of nodes) if (!positions.has(node.id)) place(node.id, 0)
  return positions
}

/**
 * Layered layout for dependency graphs (edge = "source depends on target",
 * drawn downwards). Layers are built from the bottom: a node sits one layer
 * above its highest dependency, so a service that only runs on a host is
 * drawn right above it. Order within the layers is improved by alternating
 * sweeps (mean position of neighbours), then each node is placed above the
 * centre of its dependencies without overlaps. Nodes may have their own
 * size (groups). Cycles are broken. Returns top-left corners.
 */
export function layoutLayers(
  nodes: { id: string }[],
  edges: { source: string; target: string }[],
  sizes: Map<string, Size> = new Map(),
  /** Wrap layers wider than this into several rows (e.g. inside groups). */
  maxPerRow = Number.POSITIVE_INFINITY,
): Positions {
  const size = (id: string) => sizes.get(id) ?? { w: WIDTH, h: HEIGHT }
  const known = new Set(nodes.map((node) => node.id))
  const down = new Map<string, string[]>() // dependencies
  const up = new Map<string, string[]>() // dependents
  for (const edge of edges) {
    if (!known.has(edge.source) || !known.has(edge.target)) continue
    if (edge.source === edge.target) continue
    down.set(edge.source, [...(down.get(edge.source) ?? []), edge.target])
    up.set(edge.target, [...(up.get(edge.target) ?? []), edge.source])
  }
  const rank = new Map<string, number>()
  const visiting = new Set<string>()
  const height = (id: string): number => {
    const done = rank.get(id)
    if (done !== undefined) return done
    if (visiting.has(id)) return 0 // cycle
    visiting.add(id)
    const value = Math.max(
      0,
      ...(down.get(id) ?? []).map((child) => height(child) + 1),
    )
    visiting.delete(id)
    rank.set(id, value)
    return value
  }
  const layers: string[][] = []
  for (const node of nodes) {
    const r = height(node.id)
    layers[r] = [...(layers[r] ?? []), node.id]
  }
  for (let r = 0; r < layers.length; r++) layers[r] ??= []
  // Position of a node within its layer, normalised to 0..1.
  const where = new Map<string, number>()
  const index = (row: string[]) => {
    for (const [slot, id] of row.entries())
      where.set(id, row.length > 1 ? slot / (row.length - 1) : 0.5)
  }
  for (const row of layers) index(row)
  const sortBy = (row: string[], neighbours: Map<string, string[]>) => {
    const mean = (id: string) => {
      const values = (neighbours.get(id) ?? [])
        .map((other) => where.get(other))
        .filter((value): value is number => value !== undefined)
      return values.length
        ? values.reduce((sum, value) => sum + value, 0) / values.length
        : (where.get(id) ?? 0.5)
    }
    const keyed = row.map((id) => [id, mean(id)] as const)
    keyed.sort((a, b) => a[1] - b[1])
    return keyed.map(([id]) => id)
  }
  for (let sweep = 0; sweep < 6; sweep++) {
    if (sweep % 2 === 0)
      for (let r = 1; r < layers.length; r++) {
        layers[r] = sortBy(layers[r], down)
        index(layers[r])
      }
    else
      for (let r = layers.length - 2; r >= 0; r--) {
        layers[r] = sortBy(layers[r], up)
        index(layers[r])
      }
  }
  // Long layers wrap into rows (items of one layer never depend on each
  // other, so every edge still points downwards or sideways).
  const rows: { rank: number; ids: string[] }[] = []
  for (const [rank, layer] of layers.entries())
    for (let start = 0; start < Math.max(1, layer.length); start += maxPerRow)
      rows.push({ rank, ids: layer.slice(start, start + maxPerRow) })
  // Centres: bottom layer side by side, upper layers above the centre of
  // their dependencies, pushed apart where they would overlap.
  const centre = new Map<string, number>()
  for (const { rank: r, ids: row } of rows) {
    const wanted: number[] = []
    let cursor = 0
    for (const id of row) {
      const children = (down.get(id) ?? []).filter((child) => centre.has(child))
      const w = size(id).w
      wanted.push(
        r && children.length
          ? children.reduce((sum, child) => sum + (centre.get(child) ?? 0), 0) /
              children.length
          : cursor + w / 2,
      )
      cursor += w + GAP_X
    }
    const placed: number[] = []
    for (const [slot, id] of row.entries()) {
      const previous = row[slot - 1]
      placed.push(
        slot
          ? Math.max(
              wanted[slot],
              placed[slot - 1] + size(previous).w / 2 + GAP_X + size(id).w / 2,
            )
          : wanted[slot],
      )
    }
    // Shift the row back so it stays centred on what it wanted.
    const shift =
      wanted.reduce((sum, value, slot) => sum + value - placed[slot], 0) /
      Math.max(1, row.length)
    row.forEach((id, slot) => {
      centre.set(id, placed[slot] + shift)
    })
  }
  const positions: Positions = new Map()
  let y = 0
  const topDown = [...rows].sort(
    (a, b) => b.rank - a.rank || rows.indexOf(a) - rows.indexOf(b),
  )
  for (const { ids: row } of topDown) {
    if (!row.length) continue
    for (const id of row)
      positions.set(id, { x: (centre.get(id) ?? 0) - size(id).w / 2, y })
    y += Math.max(HEIGHT, ...row.map((id) => size(id).h)) + GAP_Y * 1.5
  }
  return positions
}

type Placed = {
  /** Position relative to the parent (or the canvas). */
  position: { x: number; y: number }
  size: Size
  /** Visible parent group, if drawn inside one. */
  parentId?: string
  group?: { members: number; collapsed: boolean }
}

/**
 * Nested layered layout: members of expanded groups are laid out inside the
 * group (which grows to fit), groups and the remaining nodes on the canvas.
 * Members of collapsed groups are left out; their edges attach to the group.
 */
function layoutNested(
  nodes: GraphNode[],
  edges: GraphEdge[],
  collapsed: Set<string>,
): { placed: Map<string, Placed>; visible: Map<string, string> } {
  const byId = new Map(nodes.map((node) => [node.id, node]))
  const parentOf = (id: string) => {
    const parent = byId.get(id)?.parentId
    return parent && byId.has(parent) && parent !== id ? parent : undefined
  }
  const members = new Map<string | undefined, string[]>()
  for (const node of nodes) {
    const parent = parentOf(node.id)
    members.set(parent, [...(members.get(parent) ?? []), node.id])
  }
  // The visible stand-in of a node: itself, or its outermost collapsed group.
  const visible = new Map<string, string>()
  for (const node of nodes) {
    let shown = node.id
    let current = parentOf(node.id)
    for (let depth = 0; current && depth < 32; depth++) {
      if (collapsed.has(current)) shown = current
      current = parentOf(current)
    }
    visible.set(node.id, shown)
  }
  const placed = new Map<string, Placed>()
  const childOf = (level: string | undefined, id: string) => {
    // Ancestor of `id` that is a direct member of `level` (or undefined).
    let current: string | undefined = id
    for (let depth = 0; current && depth < 32; depth++) {
      if (parentOf(current) === level) return current
      current = parentOf(current)
    }
    return undefined
  }
  const layout = (level: string | undefined): Size => {
    const ids = (members.get(level) ?? []).filter(
      (id) => visible.get(id) === id,
    )
    const sizes = new Map<string, Size>()
    for (const id of ids) {
      const inner = (members.get(id) ?? []).length
      if (inner && !collapsed.has(id)) sizes.set(id, layout(id))
    }
    const levelEdges = edges
      .map((edge) => ({
        source: childOf(level, edge.source),
        target: childOf(level, edge.target),
      }))
      .filter(
        (edge): edge is { source: string; target: string } =>
          !!edge.source && !!edge.target && edge.source !== edge.target,
      )
    const positions = layoutLayers(
      ids.map((id) => ({ id })),
      levelEdges,
      sizes,
      level ? GROUP_ROW : Number.POSITIVE_INFINITY,
    )
    let minX = Number.POSITIVE_INFINITY
    let minY = Number.POSITIVE_INFINITY
    let maxX = Number.NEGATIVE_INFINITY
    let maxY = Number.NEGATIVE_INFINITY
    for (const id of ids) {
      const at = positions.get(id) ?? { x: 0, y: 0 }
      const own = sizes.get(id) ?? { w: WIDTH, h: HEIGHT }
      minX = Math.min(minX, at.x)
      minY = Math.min(minY, at.y)
      maxX = Math.max(maxX, at.x + own.w)
      maxY = Math.max(maxY, at.y + own.h)
    }
    const offsetX = level ? GROUP_PAD - minX : 0
    const offsetY = level ? GROUP_HEADER + GROUP_PAD - minY : 0
    for (const id of ids) {
      const at = positions.get(id) ?? { x: 0, y: 0 }
      const inner = (members.get(id) ?? []).length
      placed.set(id, {
        position: { x: at.x + offsetX, y: at.y + offsetY },
        size: sizes.get(id) ?? { w: WIDTH, h: HEIGHT },
        parentId: level,
        group: inner
          ? { members: inner, collapsed: collapsed.has(id) }
          : undefined,
      })
    }
    return {
      w: Math.max(WIDTH, maxX - minX + 2 * GROUP_PAD),
      h: maxY - minY + GROUP_HEADER + 2 * GROUP_PAD,
    }
  }
  layout(undefined)
  return { placed, visible }
}

function edgeStyle(edge: GraphEdge) {
  return {
    ...(edge.color ? { stroke: edge.color, strokeWidth: 1.5 } : {}),
    ...(edge.dashed ? { strokeDasharray: "6 4" } : {}),
    ...(edge.tone === "strong"
      ? { stroke: "var(--destructive)", strokeWidth: 2 }
      : {}),
    ...(edge.tone === "dim" ? { opacity: 0.25 } : {}),
  }
}

/** CSS variable → its current value (SVG markers and image export). */
function resolveColor(value: string) {
  const match = /^var\((--[\w-]+)\)$/.exec(value)
  if (!match || typeof document === "undefined") return value
  return (
    getComputedStyle(document.documentElement)
      .getPropertyValue(match[1])
      .trim() || value
  )
}

const slug = (text: string) =>
  text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "") || "graph"

/** The browser may write images to the clipboard (HTTPS or localhost). */
const canCopy = () =>
  typeof window !== "undefined" &&
  window.isSecureContext &&
  typeof navigator.clipboard?.write === "function" &&
  typeof ClipboardItem !== "undefined"

/**
 * PNG or SVG of the whole graph (all nodes, at full size up to 8000 px),
 * rendered from the canvas with the current theme: download it or copy it
 * to the clipboard (PNG as image, SVG as markup and, where supported, image).
 */
function ExportImage({ name }: { name: string }) {
  const flow = useReactFlow()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [busy, setBusy] = useState(false)
  const render = async (format: "png" | "svg") => {
    const viewport = document.querySelector<HTMLElement>(
      `[data-graph="${name}"] .react-flow__viewport`,
    )
    if (!viewport) throw new Error("The graph is not shown")
    const bounds = getNodesBounds(flow.getNodes())
    const pad = 40
    const scale = Math.min(1, 8000 / Math.max(bounds.width, bounds.height))
    const width = Math.ceil(bounds.width * scale + 2 * pad)
    const height = Math.ceil(bounds.height * scale + 2 * pad)
    const { x, y, zoom } = getViewportForBounds(
      bounds,
      width,
      height,
      scale,
      scale,
      pad,
    )
    const options = {
      backgroundColor: getComputedStyle(document.body).backgroundColor,
      width,
      height,
      style: {
        width: `${width}px`,
        height: `${height}px`,
        transform: `translate(${x}px, ${y}px) scale(${zoom})`,
      },
    }
    return format === "png"
      ? toPng(viewport, options)
      : toSvg(viewport, options)
  }
  const toBlob = async (url: string) => (await fetch(url)).blob()
  const act = async (format: "png" | "svg", action: "download" | "copy") => {
    setBusy(true)
    try {
      if (action === "download") {
        downloadBlob(
          await toBlob(await render(format)),
          `${slug(name)}-${new Date().toISOString().slice(0, 10)}.${format}`,
        )
        return
      }
      if (format === "png") {
        // Pass the pending blob right away: Safari only allows clipboard
        // writes started directly by the click.
        await navigator.clipboard.write([
          new ClipboardItem({
            "image/png": render("png").then(toBlob),
          }),
        ])
      } else {
        const url = await render("svg")
        const markup = decodeURIComponent(url.slice(url.indexOf(",") + 1))
        const items: Record<string, Blob> = {
          "text/plain": new Blob([markup], { type: "text/plain" }),
        }
        if (ClipboardItem.supports?.("image/svg+xml"))
          items["image/svg+xml"] = new Blob([markup], { type: "image/svg+xml" })
        await navigator.clipboard.write([new ClipboardItem(items)])
      }
      showSuccessToast(
        format === "png"
          ? "Image copied to the clipboard"
          : "SVG copied to the clipboard",
      )
    } catch (error) {
      showErrorToast(
        error instanceof Error && error.message
          ? `Export failed: ${error.message}`
          : "Export failed",
      )
    } finally {
      setBusy(false)
    }
  }
  const copy = canCopy()
  return (
    <div className="flex items-center gap-1 rounded-md border bg-card/90 px-2 py-1 text-xs shadow-xs">
      <span className="text-muted-foreground">Export</span>
      {(["png", "svg"] as const).map((format) => (
        <span key={format} className="flex items-center">
          <span className="px-1 uppercase">{format}</span>
          <button
            type="button"
            disabled={busy}
            aria-label={`Download ${format.toUpperCase()}`}
            title={`Download ${format.toUpperCase()}`}
            className="rounded p-1 hover:bg-muted disabled:opacity-50"
            onClick={() => void act(format, "download")}
          >
            <Download className="size-3.5" />
          </button>
          {copy && (
            <button
              type="button"
              disabled={busy}
              aria-label={`Copy ${format.toUpperCase()}`}
              title={`Copy ${format.toUpperCase()} to the clipboard`}
              className="rounded p-1 hover:bg-muted disabled:opacity-50"
              onClick={() => void act(format, "copy")}
            >
              <Copy className="size-3.5" />
            </button>
          )}
        </span>
      ))}
    </div>
  )
}

/** Pans to a node when `id` changes (inside the ReactFlow provider). */
type FocusRequest = { id: string; n: number }

/**
 * Pans to a node when a request comes in, keeping the zoom level (inside
 * the ReactFlow provider). Waits briefly for nodes that are just mounting,
 * e.g. after a group was expanded to reveal the node.
 */
function FocusOn({ request }: { request?: FocusRequest }) {
  const flow = useReactFlow()
  useEffect(() => {
    if (!request) return
    let tries = 0
    let timer: ReturnType<typeof setTimeout>
    const attempt = () => {
      const node = flow.getInternalNode(request.id)
      if (!node?.measured.width) {
        if (tries++ < 20) timer = setTimeout(attempt, 50)
        return
      }
      const { x, y } = node.internals.positionAbsolute
      const w = node.measured.width ?? WIDTH
      const h = node.measured.height ?? HEIGHT
      void flow.setCenter(x + w / 2, y + h / 2, {
        zoom: flow.getZoom(),
        duration: 400,
      })
    }
    attempt()
    return () => clearTimeout(timer)
  }, [request, flow])
  return null
}

/** "Find" box and "Show all" in the graph's top-left corner. */
function Finder({
  nodes,
  onPick,
}: {
  nodes: GraphNode[]
  onPick: (id: string) => void
}) {
  const flow = useReactFlow()
  const listId = useId()
  const [text, setText] = useState("")
  const pick = (value: string) => {
    const wanted = value.trim().toLowerCase()
    if (!wanted) return
    const match =
      nodes.find((node) => node.label.toLowerCase() === wanted) ??
      nodes.find((node) => node.label.toLowerCase().includes(wanted))
    if (match) onPick(match.id)
  }
  return (
    <div className="flex items-center gap-1 rounded-md border bg-card/90 p-1 shadow-xs">
      <form
        onSubmit={(event) => {
          event.preventDefault()
          pick(text)
        }}
      >
        <label htmlFor={`${listId}-find`} className="sr-only">
          Find in graph
        </label>
        <input
          id={`${listId}-find`}
          type="search"
          list={`${listId}-names`}
          placeholder="Find…"
          className="h-7 w-44 rounded border bg-background px-2 text-xs"
          value={text}
          onChange={(event) => {
            setText(event.target.value)
            if (nodes.some((node) => node.label === event.target.value))
              pick(event.target.value)
          }}
        />
        <datalist id={`${listId}-names`}>
          {nodes.map((node) => (
            <option key={node.id} value={node.label} />
          ))}
        </datalist>
      </form>
      <button
        type="button"
        className="h-7 rounded px-2 text-xs hover:bg-muted"
        onClick={() => void flow.fitView({ duration: 400 })}
      >
        Show all
      </button>
    </div>
  )
}

function Legend({ items }: { items: GraphLegendItem[] }) {
  return (
    <ul
      aria-label="Legend"
      className="space-y-1 rounded-md border bg-card/90 px-2 py-2 text-xs text-card-foreground shadow-xs"
    >
      {items.map((item) => {
        const line = (
          <svg width="24" height="6" aria-hidden="true">
            <line
              x1="0"
              y1="3"
              x2="24"
              y2="3"
              stroke={item.color}
              strokeWidth="2"
              strokeDasharray={item.dashed ? "5 3" : undefined}
            />
          </svg>
        )
        return (
          <li key={item.label}>
            {item.onToggle ? (
              <button
                type="button"
                aria-pressed={item.active !== false}
                title={item.active === false ? "Show" : "Hide"}
                className={cn(
                  "flex w-full items-center gap-2 rounded px-1 text-left hover:bg-muted",
                  item.active === false && "opacity-40 line-through",
                )}
                onClick={item.onToggle}
              >
                {line}
                {item.label}
              </button>
            ) : (
              <span className="flex items-center gap-2 px-1">
                {line}
                {item.label}
              </span>
            )}
          </li>
        )
      })}
    </ul>
  )
}

function Canvas({
  initial,
  nodes,
  edges,
  connectable,
  onNodeClick,
  onEdgeClick,
  onConnect,
  legend,
  hoverLabels,
  onSave,
  exportName,
  request,
  onPick,
  toolbar,
}: {
  initial: FlowNode[]
  nodes: GraphNode[]
  edges: Edge[]
  connectable: boolean
  onNodeClick?: (id: string) => void
  onEdgeClick?: (id: string) => void
  onConnect?: (source: string, target: string) => void
  legend?: GraphLegendItem[]
  /** Show edge labels only while the pointer is on the edge. */
  hoverLabels: boolean
  /** Called with all positions after a node was dragged. */
  onSave?: (positions: Record<string, { x: number; y: number }>) => void
  exportName: string
  request?: FocusRequest
  /** Shows the find box; called with the chosen node. */
  onPick?: (id: string) => void
  toolbar?: ReactNode
}) {
  const [flowNodes, setFlowNodes, onNodesChange] = useNodesState(initial)
  // Same structure, new data (e.g. highlight): keep positions and viewport.
  useEffect(() => {
    const byId = new Map(nodes.map((node) => [node.id, node]))
    setFlowNodes((current) =>
      current.map((node) => {
        const next = byId.get(node.id)
        return next
          ? { ...node, data: { ...node.data, ...next, connectable } as Data }
          : node
      }),
    )
  }, [nodes, connectable, setFlowNodes])
  const [hovered, setHovered] = useState<string | null>(null)
  const shown = hoverLabels
    ? edges.map((edge) =>
        edge.id === hovered
          ? { ...edge, label: edge.data?.label as string | undefined }
          : edge,
      )
    : edges
  return (
    <ReactFlow
      nodes={flowNodes}
      edges={shown}
      onNodesChange={onNodesChange}
      onEdgeMouseEnter={(_, edge) => setHovered(edge.id)}
      onEdgeMouseLeave={() => setHovered(null)}
      onNodeDragStop={(_, _node, dragged) => {
        if (!onSave) return
        // Saved per view; positions of members are relative to their group.
        const moved = new Map(dragged.map((node) => [node.id, node.position]))
        onSave(
          Object.fromEntries(
            flowNodes.map((node) => [
              node.id,
              moved.get(node.id) ?? node.position,
            ]),
          ),
        )
      }}
      nodeTypes={nodeTypes}
      onNodeClick={(_, node) => onNodeClick?.(node.id)}
      onEdgeClick={(_, edge) => onEdgeClick?.(edge.id)}
      onConnect={(connection: Connection) =>
        onConnect?.(connection.source, connection.target)
      }
      nodesConnectable={connectable}
      // Dropping anywhere on a node reaches its top handle.
      connectionRadius={HEIGHT}
      fitView
      minZoom={0.1}
    >
      <Background />
      <Controls showInteractive={false} />
      <MiniMap pannable zoomable />
      <FocusOn request={request} />
      {onPick && (
        <Panel position="top-left">
          <Finder nodes={nodes} onPick={onPick} />
        </Panel>
      )}
      <Panel position="top-right" className="space-y-2">
        <ExportImage name={exportName} />
        {toolbar}
        {legend && legend.length > 0 && <Legend items={legend} />}
      </Panel>
    </ReactFlow>
  )
}

/**
 * Graph of nodes and edges with zoom, minimap and click handling, themed by
 * the app's CSS variables (light and dark). With `onConnect`, dragging from a
 * node's lower handle to another node reports a new edge.
 *
 * Layered graphs (`layout="layers"`) draw members (`parentId`) inside their
 * group node; `collapsed` groups hide them and take over their edges
 * (`onToggleGroup`). With `storageKey`, dragged positions are kept per view
 * in the browser; `focusId` pans to a node. `searchable` adds a find box
 * (members of collapsed groups are revealed) and "Show all"; `onFound` gets
 * the found node.
 */
export function Graph({
  nodes,
  edges,
  onNodeClick,
  onEdgeClick,
  onConnect,
  layout = "tree",
  legend,
  collapsed,
  onToggleGroup,
  storageKey,
  focusId,
  searchable = false,
  onFound,
  toolbar,
  className,
  label,
}: {
  nodes: GraphNode[]
  edges: GraphEdge[]
  onNodeClick?: (id: string) => void
  onEdgeClick?: (id: string) => void
  onConnect?: (source: string, target: string) => void
  layout?: "tree" | "layers"
  /** Shown in the top-right corner, e.g. colours of relation kinds. */
  legend?: GraphLegendItem[]
  collapsed?: Set<string>
  onToggleGroup?: (id: string) => void
  storageKey?: string
  focusId?: string
  searchable?: boolean
  onFound?: (id: string) => void
  /** Extra controls in the top-right corner (above the legend). */
  toolbar?: ReactNode
  className?: string
  /** Accessible name of the graph region. */
  label: string
}) {
  const connectable = Boolean(onConnect)
  const layered = layout === "layers"
  const [resets, setResets] = useState(0)
  const saved = useGraphLayout(storageKey)
  const [request, setRequest] = useState<FocusRequest | undefined>()
  useEffect(() => {
    if (focusId)
      setRequest((previous) => ({ id: focusId, n: (previous?.n ?? 0) + 1 }))
  }, [focusId])
  const find = (id: string) => {
    // Reveal the node: expand every collapsed group around it.
    const parents = new Map(nodes.map((node) => [node.id, node.parentId]))
    let current = parents.get(id)
    for (let depth = 0; current && depth < 32; depth++) {
      if (collapsed?.has(current)) onToggleGroup?.(current)
      current = parents.get(current)
    }
    onFound?.(id)
    setRequest((previous) => ({ id, n: (previous?.n ?? 0) + 1 }))
  }
  const closed = collapsed ?? new Set<string>()
  const structure = JSON.stringify([
    layout,
    nodes.map((node) => [node.id, node.label, node.sublabel, node.parentId]),
    edges.map((edge) => [edge.source, edge.target, edge.label]),
    [...closed].sort(),
    storageKey,
    resets,
    saved.ready,
    saved.server,
  ])
  // biome-ignore lint/correctness/useExhaustiveDependencies: layout only changes with the structure; highlights are synced by Canvas.
  const { initial, visible } = useMemo(() => {
    const savedPositions = saved.positions
    if (!layered) {
      const positions = layoutTree(nodes, edges)
      return {
        visible: new Map(nodes.map((node) => [node.id, node.id])),
        initial: nodes.map(
          (node): FlowNode => ({
            id: node.id,
            type: "item",
            position: savedPositions[node.id] ??
              positions.get(node.id) ?? { x: 0, y: 0 },
            data: { ...node, connectable } as Data,
            draggable: true,
            connectable,
          }),
        ),
      }
    }
    const result = layoutNested(nodes, edges, closed)
    const byId = new Map(nodes.map((node) => [node.id, node]))
    const flow: FlowNode[] = []
    // Parents must come before their members.
    const add = (parent: string | undefined) => {
      for (const [id, item] of result.placed) {
        if (item.parentId !== parent) continue
        const node = byId.get(id)
        if (!node) continue
        const expanded = item.group && !item.group.collapsed
        flow.push({
          id,
          type: expanded ? "group" : "item",
          position: savedPositions[id] ?? item.position,
          ...(item.parentId
            ? { parentId: item.parentId, extent: "parent" as const }
            : {}),
          ...(expanded ? { width: item.size.w, height: item.size.h } : {}),
          data: {
            ...node,
            connectable,
            members: item.group?.members,
            collapsed: item.group?.collapsed,
            onToggle: item.group ? () => onToggleGroup?.(id) : undefined,
          } as Data,
          draggable: true,
          connectable,
          ...(expanded ? { zIndex: -1 } : {}),
        })
        if (expanded) add(id)
      }
    }
    add(undefined)
    return { initial: flow, visible: result.visible }
  }, [structure])
  // Edges to hidden members attach to their collapsed group; containment
  // replaces the edge from a member to its own group.
  const seen = new Set<string>()
  const flowEdges: Edge[] = []
  for (const edge of edges) {
    const source = visible.get(edge.source) ?? edge.source
    const target = visible.get(edge.target) ?? edge.target
    if (source === target) continue
    const member = nodes.find((node) => node.id === edge.source)
    if (layered && member?.parentId === target && source === edge.source)
      continue
    const key = `${source}->${target}:${edge.color ?? ""}`
    if (seen.has(key)) continue
    seen.add(key)
    flowEdges.push({
      id: edge.id ?? `${source}->${target}`,
      source,
      target,
      // Layered graphs show labels on hover only (see Canvas).
      label: layered ? undefined : edge.label,
      data: { label: edge.label },
      // Curves keep parallel edges apart; right angles merge into buses.
      type: layered ? "default" : "smoothstep",
      animated: edge.tone === "strong",
      style: edgeStyle(edge),
      interactionWidth: 16,
      zIndex: 1,
      markerEnd: layered
        ? {
            type: MarkerType.ArrowClosed,
            color: resolveColor(
              edge.tone === "strong"
                ? "var(--destructive)"
                : (edge.color ?? "var(--muted-foreground)"),
            ),
          }
        : undefined,
      labelBgStyle: { fill: "var(--card)" },
      labelStyle: { fill: "var(--muted-foreground)" },
    })
  }
  return (
    <section
      aria-label={label}
      data-graph={label}
      className={cn(
        "h-[70vh] min-h-96 overflow-hidden rounded-md border",
        "[--xy-background-color:var(--background)] [--xy-edge-stroke:var(--muted-foreground)] [--xy-minimap-background-color:var(--card)] [--xy-controls-button-background-color:var(--card)] [--xy-controls-button-color:var(--foreground)] [--xy-controls-button-border-color:var(--border)]",
        className,
      )}
    >
      {/* A new structure re-mounts the canvas (fresh layout and fit). */}
      {!saved.ready ? (
        <p className="p-4 text-sm text-muted-foreground">Loading layout…</p>
      ) : (
        <Canvas
          key={structure}
          initial={initial}
          nodes={nodes}
          edges={flowEdges}
          connectable={connectable}
          onNodeClick={onNodeClick}
          onEdgeClick={onEdgeClick}
          onConnect={onConnect}
          legend={legend}
          hoverLabels={layered}
          onSave={storageKey ? saved.save : undefined}
          exportName={label}
          request={request}
          onPick={searchable ? find : undefined}
          toolbar={
            storageKey && saved.count > 0 ? (
              <>
                {toolbar}
                <button
                  type="button"
                  className="w-full rounded-md border bg-card/90 px-2 py-1 text-xs shadow-xs hover:bg-muted"
                  title={
                    saved.server
                      ? "Saved on the server for everyone"
                      : "Saved in this browser"
                  }
                  onClick={async () => {
                    await saved.reset()
                    setResets((count) => count + 1)
                  }}
                >
                  Reset layout
                </button>
              </>
            ) : (
              toolbar
            )
          }
        />
      )}
    </section>
  )
}
