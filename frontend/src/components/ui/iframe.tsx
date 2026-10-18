import type * as React from "react"
import { useState } from "react"
import { Loader2 } from "lucide-react"

import { cn } from "@/lib/utils"

type IframeProps = React.ComponentProps<"iframe"> & {
  title: string
  showLoader?: boolean
}

function Iframe({
  className,
  title,
  width = "100%",
  height = 600,
  loading = "lazy",
  showLoader = true,
  src,
  srcDoc,
  onLoad,
  onError,
  ...props
}: IframeProps) {
  const [loadState, setLoadState] = useState({ src, srcDoc, pending: true })
  if (loadState.src !== src || loadState.srcDoc !== srcDoc) {
    setLoadState({ src, srcDoc, pending: true })
  }

  return (
    <div className="relative" style={{ width }}>
      <iframe
        data-slot="iframe"
        title={title}
        width="100%"
        height={height}
        loading={loading}
        className={cn("block rounded-md border border-input", className)}
        {...props}
        src={src}
        srcDoc={srcDoc}
        onLoad={(event) => {
          setLoadState({ src, srcDoc, pending: false })
          onLoad?.(event)
        }}
        onError={(event) => {
          setLoadState({ src, srcDoc, pending: false })
          onError?.(event)
        }}
      />
      {showLoader && loadState.pending && (
        <div
          role="status"
          className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-md bg-background/80"
        >
          <Loader2
            aria-hidden="true"
            className="size-6 animate-spin text-muted-foreground"
          />
          <span className="sr-only">Loading {title}…</span>
        </div>
      )}
    </div>
  )
}

export { Iframe, type IframeProps }
