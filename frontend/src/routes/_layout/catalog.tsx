import { createFileRoute } from "@tanstack/react-router"
import { LibraryBig } from "lucide-react"
import { ServiceCatalog } from "@/components/Assets/Catalog"
import { PageHeader } from "@/components/Common/PageHeader"

export const Route = createFileRoute("/_layout/catalog")({
  staticData: { breadcrumb: "Service catalog" },
  component: Catalog,
  head: () => ({ meta: [{ title: "Service catalog" }] }),
})

function Catalog() {
  return (
    <div className="space-y-6">
      <PageHeader
        title={
          <>
            <LibraryBig aria-hidden="true" /> Service catalog
          </>
        }
        description="The services you can use, with links, instructions and whom to contact."
      />
      <ServiceCatalog />
    </div>
  )
}
