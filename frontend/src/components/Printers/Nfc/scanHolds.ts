import { useEffect } from "react"

/**
 * While a tag is read or written on purpose ("Read tag", "Write to tag"), the
 * app-wide scan dialog stays closed so the same tag does not open two dialogs.
 */
let holds = 0
let releasedAt = 0
// Scans arriving just after a read/write finished belong to it as well.
const GRACE_MS = 3000

export function scansHeld() {
  return holds > 0 || Date.now() - releasedAt < GRACE_MS
}

export function useHoldScans(active: boolean) {
  useEffect(() => {
    if (!active) return
    holds += 1
    return () => {
      holds -= 1
      releasedAt = Date.now()
    }
  }, [active])
}
