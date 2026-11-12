import { createFileRoute, Link } from "@tanstack/react-router"
import { ShieldOff } from "lucide-react"
import { useAdminSections } from "@/components/Admin/sections"
import { EmptyState } from "@/components/Common/EmptyState"
import { PageHeader } from "@/components/Common/PageHeader"
import { cardVariants } from "@/components/ui/card"

export const Route = createFileRoute("/_layout/administration")({
  staticData: { breadcrumb: "Administration" },
  component: Administration,
  head: () => ({ meta: [{ title: "Administration" }] }),
})

/** Entry page for all administration areas the user may open. */
function Administration() {
  const sections = useAdminSections()
  return (
    <div className="space-y-8">
      <PageHeader
        title="Administration"
        description="Access, printer and system management."
      />
      {sections.length === 0 && (
        <EmptyState
          icon={ShieldOff}
          title="No administration areas"
          description="Your account has no administrative permissions."
        />
      )}
      {sections.map((section) => {
        const id = `admin-${section.label.toLowerCase()}`
        return (
          <section
            key={section.label}
            aria-labelledby={id}
            className="space-y-3"
          >
            <h2 id={id} className="text-lg font-semibold">
              {section.label}
            </h2>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
              {section.items.map((item) => (
                <Link
                  key={`${item.path}:${item.search?.tab ?? ""}`}
                  to={item.path}
                  search={item.search}
                  className={cardVariants({
                    interactive: true,
                    className: "space-y-2 p-4",
                  })}
                >
                  <div className="flex items-center gap-2">
                    <item.icon aria-hidden="true" className="size-5 shrink-0" />
                    <h3 className="font-semibold">{item.title}</h3>
                  </div>
                  <p className="text-sm text-muted-foreground">
                    {item.description}
                  </p>
                </Link>
              ))}
            </div>
          </section>
        )
      })}
    </div>
  )
}
