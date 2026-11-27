import { useQuery } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { Bot, Camera, Nfc, Printer, Puzzle, Radio, Server } from "lucide-react"
import type { AgentPublic, DevicePublic, PrinterOverview } from "@/client"
import {
  agentsListingOptions,
  devicesListDevicesOptions,
  printersReadDashboardOptions,
} from "@/client/@tanstack/react-query.gen"
import {
  Graph,
  type GraphEdge,
  type GraphNode,
  type GraphStatus,
} from "@/components/Common/Graph"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { formatTimestamp } from "@/utils"

const BACKEND = "backend"

/** Agent: online, enabled but not connected, or switched off. */
const agentStatus = (agent: AgentPublic): GraphStatus =>
  !agent.enabled ? "off" : agent.online ? "ok" : "warn"

const connectionStatus: Record<PrinterOverview["connection"], GraphStatus> = {
  online: "ok",
  stale: "warn",
  offline: "off",
  unknown: "unknown",
}

/** Configuration state of an agent as a small badge (or nothing if fine). */
function ConfigBadge({ agent }: { agent: AgentPublic }) {
  if (agent.config_error)
    return (
      <Badge variant="danger" title={agent.config_error}>
        config error
      </Badge>
    )
  if (agent.applied_revision < agent.config_revision)
    return (
      <Badge
        variant="warning"
        title={`Revision ${agent.config_revision} not applied yet (agent has ${agent.applied_revision})`}
      >
        pending
      </Badge>
    )
  return null
}

function instanceIcon(plugin: string) {
  if (plugin === "nfc") return Nfc
  return Puzzle
}

/** Graph nodes and edges: backend → agents → printers/readers → cameras. */
function buildTopology(
  agents: AgentPublic[],
  printers: PrinterOverview[],
  devices: DevicePublic[],
) {
  const nodes: GraphNode[] = [
    {
      id: BACKEND,
      label: "This app",
      sublabel: "Backend",
      icon: Server,
      status: "ok",
      accent: "var(--chart-1)",
    },
  ]
  const edges: GraphEdge[] = []
  const printerById = new Map(printers.map((printer) => [printer.id, printer]))
  const assigned = new Set<string>()
  const addPrinter = (printer: PrinterOverview, parent: string) => {
    if (assigned.has(printer.id)) {
      // Also configured on another agent: only draw the line.
      edges.push({ source: parent, target: printer.id, dashed: true })
      return
    }
    assigned.add(printer.id)
    nodes.push({
      id: printer.id,
      label: printer.name,
      sublabel: [printer.provider, printer.connection].join(" · "),
      icon: Printer,
      status: printer.is_active ? connectionStatus[printer.connection] : "off",
      accent: "var(--chart-4)",
    })
    edges.push({ source: parent, target: printer.id })
    for (const camera of printer.cameras) {
      const id = `camera:${printer.id}:${camera.id}`
      nodes.push({
        id,
        label: camera.name,
        sublabel: "Camera",
        icon: Camera,
        variant: "muted",
      })
      edges.push({ source: printer.id, target: id })
    }
  }
  for (const agent of agents) {
    const id = `agent:${agent.id}`
    nodes.push({
      id,
      label: agent.name,
      sublabel: [
        agent.agent_type,
        agent.agent_version ? `v${agent.agent_version}` : null,
        agent.online
          ? "online"
          : agent.last_seen_at
            ? `seen ${formatTimestamp(agent.last_seen_at)}`
            : "never connected",
      ]
        .filter(Boolean)
        .join(" · "),
      icon: Bot,
      status: agentStatus(agent),
      accent: "var(--chart-2)",
      badge: <ConfigBadge agent={agent} />,
    })
    edges.push({ source: BACKEND, target: id, dashed: !agent.online })
    for (const instance of agent.configuration.instances) {
      if (!instance.enabled || instance.plugin === "system") continue
      const printerId = instance.config?.printer_id
      const printer =
        typeof printerId === "string" ? printerById.get(printerId) : undefined
      if (printer) {
        addPrinter(printer, id)
        continue
      }
      const node = `instance:${agent.id}:${instance.id}`
      nodes.push({
        id: node,
        label:
          instance.name ||
          (instance.plugin === "nfc" ? "NFC reader" : instance.plugin),
        sublabel: instance.plugin,
        icon: instanceIcon(instance.plugin),
        variant: "muted",
      })
      edges.push({ source: id, target: node })
    }
  }
  // Printers no agent is configured for.
  for (const printer of printers)
    if (!assigned.has(printer.id)) {
      addPrinter(printer, BACKEND)
      const node = nodes.find((item) => item.id === printer.id)
      if (node) {
        node.sublabel = `${node.sublabel} · no agent`
        node.status = "warn"
      }
    }
  for (const device of devices) {
    const id = `device:${device.id}`
    nodes.push({
      id,
      label: device.name,
      sublabel: [
        device.kind,
        device.firmware,
        device.online
          ? "online"
          : `seen ${formatTimestamp(device.last_seen_at, "never")}`,
      ]
        .filter(Boolean)
        .join(" · "),
      icon: Radio,
      status: !device.enabled ? "off" : device.online ? "ok" : "warn",
      accent: "var(--chart-3)",
    })
    edges.push({ source: BACKEND, target: id, dashed: !device.online })
  }
  return { nodes, edges }
}

/**
 * Read-only map of the print farm's connections: the backend, its agents
 * (online state, version, configuration applied or not) with the printers
 * and readers they run, the printers' cameras, and the stations. Click an
 * agent for its details, a printer for its page.
 */
export function AgentTopology({
  onOpenAgent,
}: {
  onOpenAgent: (id: string) => void
}) {
  const navigate = useNavigate()
  // Refreshes like the list; the topology changes rarely.
  const agents = useQuery({
    ...agentsListingOptions({ query: { limit: 100 } }),
    refetchInterval: 15000,
  })
  const dashboard = useQuery({
    ...printersReadDashboardOptions(),
    refetchInterval: 15000,
  })
  const devices = useQuery({
    ...devicesListDevicesOptions({ query: { limit: 100 } }),
    refetchInterval: 15000,
  })
  const pending = agents.isPending || dashboard.isPending || devices.isPending
  const error = agents.isError || dashboard.isError || devices.isError
  const { nodes, edges } = buildTopology(
    agents.data ?? [],
    dashboard.data?.data ?? [],
    devices.data ?? [],
  )
  return (
    <div className="space-y-2">
      <QueryState
        pending={pending}
        error={error}
        loadingMessage="Loading the topology…"
        errorMessage="Could not load agents, printers or stations."
        onRetry={() => {
          void agents.refetch()
          void dashboard.refetch()
          void devices.refetch()
        }}
      />
      {!pending && !error && (
        <>
          <p className="text-sm text-muted-foreground">
            Dashed lines: not connected right now. Click an agent for its
            details, a printer to open it.
          </p>
          <Graph
            label="Agent topology"
            searchable
            nodes={nodes}
            edges={edges}
            storageKey="agents"
            onNodeClick={(id) => {
              if (id.startsWith("agent:")) onOpenAgent(id.slice(6))
              else if (id.startsWith("device:"))
                void navigate({ to: "/devices", search: { tab: "devices" } })
              else if (id.startsWith("camera:"))
                void navigate({
                  to: "/printer-dashboard/$printerId",
                  params: { printerId: id.split(":")[1] },
                })
              else if (id !== BACKEND && !id.startsWith("instance:"))
                void navigate({
                  to: "/printer-dashboard/$printerId",
                  params: { printerId: id },
                })
            }}
          />
        </>
      )}
    </div>
  )
}
