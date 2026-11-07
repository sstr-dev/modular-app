import { Download } from "lucide-react"
import type { EnrollmentPublic } from "@/client"
import { client } from "@/client/client.gen"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { formatTimestamp } from "@/utils"

/** Saves the one-time registration, plus the backend URL, as a JSON file. */
function downloadRegistration(registration: EnrollmentPublic) {
  const base = (client.getConfig().baseURL || window.location.origin).replace(
    /\/$/,
    "",
  )
  const backendUrl = new URL(`${base}/api/v1/agents`, window.location.origin)
    .href
  const blob = new Blob(
    [JSON.stringify({ ...registration, backend_url: backendUrl }, null, 2)],
    { type: "application/json" },
  )
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = `agent-${registration.agent_id}-enrollment.json`
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function RegistrationDialog({
  registration,
  onClose,
}: {
  registration: EnrollmentPublic | null
  onClose: () => void
}) {
  return (
    <Dialog
      open={!!registration}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Agent registration ready</DialogTitle>
          <DialogDescription>
            Download the file for your agent. It can be used once and expires{" "}
            {formatTimestamp(registration?.expires_at)}.
          </DialogDescription>
        </DialogHeader>
        <p className="text-sm">
          Keep this file private. After registration, the agent stores its own
          credentials.
        </p>
        <p className="break-all font-mono text-xs">{registration?.agent_id}</p>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button
            onClick={() => registration && downloadRegistration(registration)}
          >
            <Download />
            Download registration
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
