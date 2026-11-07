import { useBlocker } from "@tanstack/react-router"
import { useCallback, useRef } from "react"
import { useConfirm } from "@/components/Common/ConfirmProvider"

/**
 * Guards unsaved edits: asks before route changes and warns on tab close.
 * `dirty` may be a value or a getter (for edits tracked in a ref).
 * Returns `confirmDiscard()` for in-page actions such as closing an editor;
 * it resolves to true when there is nothing to lose or the user agrees.
 */
export function useUnsavedChanges(
  dirty: boolean | (() => boolean),
  what = "changes",
) {
  const confirm = useConfirm()
  const latest = useRef(dirty)
  latest.current = dirty
  const isDirty = useCallback(
    () =>
      typeof latest.current === "function" ? latest.current() : latest.current,
    [],
  )
  const confirmDiscard = useCallback(
    async () =>
      !isDirty() ||
      confirm({
        title: `Discard unsaved ${what}?`,
        description: "Your edits will be lost.",
        confirmLabel: "Discard",
        cancelLabel: "Keep editing",
        destructive: true,
      }),
    [confirm, isDirty, what],
  )
  useBlocker({
    shouldBlockFn: async () => !(await confirmDiscard()),
    enableBeforeUnload: isDirty,
  })
  return { confirmDiscard }
}
