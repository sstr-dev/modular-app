import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { LoadingButton } from "@/components/ui/loading-button"
import { cn } from "@/lib/utils"

/** Dialog frame shared by the asset master-data forms. */
export function EditDialog({
  title,
  description,
  pending,
  submitLabel,
  onSubmit,
  onClose,
  children,
  wide = false,
}: {
  title: string
  description: ReactNode
  pending: boolean
  submitLabel: string
  onSubmit: () => void
  onClose: () => void
  children: ReactNode
  wide?: boolean
}) {
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !pending) onClose()
      }}
    >
      <DialogContent
        className={cn(
          "max-h-[90vh] overflow-y-auto",
          wide ? "sm:max-w-3xl" : "sm:max-w-xl",
        )}
        showCloseButton={!pending}
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            // React forwards events through portals: a dialog opened from
            // another dialog's form would submit that form too.
            event.stopPropagation()
            onSubmit()
          }}
        >
          {children}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton type="submit" loading={pending}>
              {submitLabel}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
