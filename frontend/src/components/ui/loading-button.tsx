import { Slottable } from "@radix-ui/react-slot"
import type * as React from "react"

import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"

/** A Button that shows a spinner and is disabled while `loading`. */
function LoadingButton({
  loading = false,
  disabled,
  children,
  ...props
}: React.ComponentProps<typeof Button> & { loading?: boolean }) {
  return (
    <Button disabled={loading || disabled} aria-busy={loading} {...props}>
      {loading && <Spinner aria-hidden="true" role={undefined} />}
      <Slottable>{children}</Slottable>
    </Button>
  )
}

export { LoadingButton }
