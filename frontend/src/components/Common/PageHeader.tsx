import type { ReactNode } from "react"

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: ReactNode
  description: ReactNode
  actions?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1
          data-page-title
          className="flex items-center gap-2 text-xl font-semibold"
        >
          {title}
        </h1>
        <p data-page-description className="text-sm text-muted-foreground">
          {description}
        </p>
      </div>
      {actions}
    </div>
  )
}
