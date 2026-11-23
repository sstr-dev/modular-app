import "@xyflow/react/dist/style.css"
import {
  Background,
  type Connection,
  Controls,
  type Edge,
  Handle,
  MarkerType,
  MiniMap,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
  useNodesState,
} from "@xyflow/react"
import type { LucideIcon } from "lucide-react"
import { type ReactNode, useEffect, useMemo } from "react"
import { cn } from "@/lib/utils"

/** Highlight of a node: the selected one, strongly/weakly affected, faded. */
export type GraphTone = "focus" | "strong" | "weak" | "dim"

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
}

type Data = GraphNode & { connectable: boolean } & Record<string, unknown>
type FlowNode = Node<Data, "item">

const WIDTH = 210
const HEIGHT = 64
const GAP_X = 24
const GAP_Y = 56

const tones: Record<GraphTone, string> = {
  focus: "ring-2 ring-primary ring-offset-2 ring-offset-background",
  strong: "border-destructive bg-destructive/10",
  weak: "border-warning bg-warning/10",
  dim: "opacity-40",
}

function ItemNode({ data }: NodeProps<FlowNode>) {
  const Icon = data.icon
  const handle = data.connectable
    ? "!size-2.5 !border-background !bg-primary"
    : "opacity-0"
  return (
    <div
      className={cn(
        "flex items-center gap-2 rounded-md border bg-card px-3 py-2 text-card-foreground shadow-xs transition-opacity",
        data.variant === "muted" && "border-dashed bg-muted/40",
        data.tone && tones[data.tone],
      )}
      style={{ width: WIDTH, height: HEIGHT }}
    >
      <Handle type="target" position={Position.Top} className={handle} />
      {Icon && <Icon className="size-4 shrink-0 text-muted-foreground" />}
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium" title={data.label}>
          {data.label}
        </div>
        {data.sublabel && (
          <div className="truncate text-xs text-muted-foreground">
            {data.sublabel}
          </div>
        )}
      </div>
      {data.badge}
      <Handle type="source" position={Position.Bottom} className={handle} />
    </div>
  )
}

const nodeTypes = { item: ItemNode }

type Positions = Map<string, { x: number; y: number }>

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
 * Layered layout for graphs where nodes have several parents (dependencies):
 * a node's layer is the longest path from a node without incoming edges, so
 * every edge points downwards. Within a layer nodes are ordered by the mean
 * position of their parents to keep edges short. Cycles are broken.
 */
export function layoutLayers(
  nodes: GraphNode[],
  edges: GraphEdge[],
): Positions {
  const known = new Set(nodes.map((node) => node.id))
  const parents = new Map<string, string[]>()
  for (const edge of edges) {
    if (!known.has(edge.source) || !known.has(edge.target)) continue
    if (edge.source === edge.target) continue
    parents.set(edge.target, [...(parents.get(edge.target) ?? []), edge.source])
  }
  const layer = new Map<string, number>()
  const visiting = new Set<string>()
  const depth = (id: string): number => {
    const known = layer.get(id)
    if (known !== undefined) return known
    if (visiting.has(id)) return 0 // cycle
    visiting.add(id)
    const value = Math.max(
      0,
      ...(parents.get(id) ?? []).map((parent) => depth(parent) + 1),
    )
    visiting.delete(id)
    layer.set(id, value)
    return value
  }
  const rows: string[][] = []
  for (const node of nodes) {
    const row = depth(node.id)
    rows[row] = [...(rows[row] ?? []), node.id]
  }
  const order = new Map<string, number>()
  const positions: Positions = new Map()
  for (const [index, row = []] of rows.entries()) {
    const mean = (id: string) => {
      const placed = (parents.get(id) ?? [])
        .map((parent) => order.get(parent))
        .filter((value): value is number => value !== undefined)
      return placed.length
        ? placed.reduce((sum, value) => sum + value, 0) / placed.length
        : Number.POSITIVE_INFINITY
    }
    const sorted = index ? [...row].sort((a, b) => mean(a) - mean(b)) : row
    const offset = ((sorted.length - 1) * (WIDTH + GAP_X)) / 2
    sorted.forEach((id, slot) => {
      order.set(id, slot - (sorted.length - 1) / 2)
      positions.set(id, {
        x: slot * (WIDTH + GAP_X) - offset,
        y: index * (HEIGHT + GAP_Y * 1.5),
      })
    })
  }
  return positions
}

function edgeStyle(edge: GraphEdge) {
  return {
    ...(edge.dashed ? { strokeDasharray: "6 4" } : {}),
    ...(edge.tone === "strong"
      ? { stroke: "var(--destructive)", strokeWidth: 2 }
      : {}),
    ...(edge.tone === "dim" ? { opacity: 0.25 } : {}),
  }
}

function Canvas({
  initial,
  nodes,
  edges,
  connectable,
  onNodeClick,
  onEdgeClick,
  onConnect,
}: {
  initial: FlowNode[]
  nodes: GraphNode[]
  edges: Edge[]
  connectable: boolean
  onNodeClick?: (id: string) => void
  onEdgeClick?: (id: string) => void
  onConnect?: (source: string, target: string) => void
}) {
  const [flowNodes, setFlowNodes, onNodesChange] = useNodesState(initial)
  // Same structure, new data (e.g. highlight): keep positions and viewport.
  useEffect(() => {
    const byId = new Map(nodes.map((node) => [node.id, node]))
    setFlowNodes((current) =>
      current.map((node) => {
        const next = byId.get(node.id)
        return next ? { ...node, data: { ...next, connectable } as Data } : node
      }),
    )
  }, [nodes, connectable, setFlowNodes])
  return (
    <ReactFlow
      nodes={flowNodes}
      edges={edges}
      onNodesChange={onNodesChange}
      nodeTypes={nodeTypes}
      onNodeClick={(_, node) => onNodeClick?.(node.id)}
      onEdgeClick={(_, edge) => onEdgeClick?.(edge.id)}
      onConnect={(connection: Connection) =>
        onConnect?.(connection.source, connection.target)
      }
      nodesConnectable={connectable}
      // Dropping anywhere on a node (64 px high) reaches its top handle.
      connectionRadius={HEIGHT}
      fitView
      minZoom={0.1}
    >
      <Background />
      <Controls showInteractive={false} />
      <MiniMap pannable zoomable />
    </ReactFlow>
  )
}

/**
 * Graph of nodes and edges with zoom, minimap and click handling, themed by
 * the app's CSS variables (light and dark). With `onConnect`, dragging from a
 * node's lower handle to another node reports a new edge.
 */
export function Graph({
  nodes,
  edges,
  onNodeClick,
  onEdgeClick,
  onConnect,
  layout = "tree",
  className,
  label,
}: {
  nodes: GraphNode[]
  edges: GraphEdge[]
  onNodeClick?: (id: string) => void
  onEdgeClick?: (id: string) => void
  onConnect?: (source: string, target: string) => void
  layout?: "tree" | "layers"
  className?: string
  /** Accessible name of the graph region. */
  label: string
}) {
  const connectable = Boolean(onConnect)
  const structure = JSON.stringify([
    layout,
    nodes.map((node) => [node.id, node.label, node.sublabel]),
    edges.map((edge) => [edge.source, edge.target, edge.label]),
  ])
  // biome-ignore lint/correctness/useExhaustiveDependencies: positions only change with the structure; highlights are synced by Canvas.
  const initial = useMemo(() => {
    const positions = (layout === "layers" ? layoutLayers : layoutTree)(
      nodes,
      edges,
    )
    return nodes.map(
      (node): FlowNode => ({
        id: node.id,
        type: "item",
        position: positions.get(node.id) ?? { x: 0, y: 0 },
        data: { ...node, connectable } as Data,
        draggable: true,
        connectable,
      }),
    )
  }, [structure])
  const flowEdges = edges.map(
    (edge): Edge => ({
      id: edge.id ?? `${edge.source}->${edge.target}`,
      source: edge.source,
      target: edge.target,
      label: edge.label,
      type: "smoothstep",
      animated: edge.tone === "strong",
      style: edgeStyle(edge),
      markerEnd:
        layout === "layers" ? { type: MarkerType.ArrowClosed } : undefined,
      labelBgStyle: { fill: "var(--card)" },
      labelStyle: { fill: "var(--muted-foreground)" },
    }),
  )
  return (
    <section
      aria-label={label}
      className={cn(
        "h-[70vh] min-h-96 overflow-hidden rounded-md border",
        "[--xy-background-color:var(--background)] [--xy-edge-stroke:var(--muted-foreground)] [--xy-minimap-background-color:var(--card)] [--xy-controls-button-background-color:var(--card)] [--xy-controls-button-color:var(--foreground)] [--xy-controls-button-border-color:var(--border)]",
        className,
      )}
    >
      {/* A new structure re-mounts the canvas (fresh layout and fit). */}
      <Canvas
        key={structure}
        initial={initial}
        nodes={nodes}
        edges={flowEdges}
        connectable={connectable}
        onNodeClick={onNodeClick}
        onEdgeClick={onEdgeClick}
        onConnect={onConnect}
      />
    </section>
  )
}
