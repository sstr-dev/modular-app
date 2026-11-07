import type { WorkerPublic } from "@/client"
import { Disclosure } from "@/components/Common/Disclosure"
import { Badge } from "@/components/ui/badge"
import { cardVariants } from "@/components/ui/card"
import { formatSeconds } from "./tasks"

/** One registered worker from the presence snapshot. */
export function WorkerCard({ worker }: { worker: WorkerPublic }) {
  return (
    <section
      className={cardVariants({ className: "space-y-3 p-4" })}
      aria-label={worker.name}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="break-all font-semibold">{worker.name}</h2>
        <Badge variant={worker.state === "offline" ? "outline" : "secondary"}>
          {worker.state}
        </Badge>
      </div>
      <p className="break-all font-mono text-xs text-muted-foreground">
        {worker.id}
      </p>
      <dl className="flex flex-wrap gap-5 text-sm">
        {(
          [
            ["Concurrency", worker.concurrency],
            ["Active at last heartbeat", worker.active_tasks],
            ["Tasks processed", worker.processed],
            ["Started", formatSeconds(worker.started_at)],
            ["Last seen", formatSeconds(worker.last_seen)],
          ] as const
        ).map(([label, value]) => (
          <div key={label}>
            <dt className="text-muted-foreground">{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-sm">Queues: {worker.queues.join(", ") || "—"}</p>
      <Disclosure
        summary={`Registered task types (${worker.task_types.length})`}
      >
        <ul className="space-y-1">
          {worker.task_types.map((name) => (
            <li key={name} className="break-all font-mono text-xs">
              {name}
            </li>
          ))}
        </ul>
      </Disclosure>
    </section>
  )
}
