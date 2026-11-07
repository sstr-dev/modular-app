import { StatusBadge } from "@/components/Common/StatusBadge"

/** For plugins "running" means healthy, not "in progress". */
export function PluginStatusBadge({ status }: { status: string }) {
  return (
    <StatusBadge
      status={status}
      variant={status === "running" ? "success" : undefined}
    />
  )
}
