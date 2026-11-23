import { useQuery } from "@tanstack/react-query"
import { ExternalLink, LibraryBig, Mail } from "lucide-react"
import { useState } from "react"
import type { CatalogEntry } from "@/client"
import { assetsServiceCatalogOptions } from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { serviceStatuses, serviceStatusVariant } from "./Services"

function Entry({ entry }: { entry: CatalogEntry }) {
  return (
    <article className={cardVariants({ className: "space-y-2 p-4" })}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium">{entry.name}</h3>
        {entry.status !== "active" && (
          <Badge variant={serviceStatusVariant(entry.status)}>
            {serviceStatuses[entry.status]}
          </Badge>
        )}
      </div>
      {entry.description && (
        <p className="whitespace-pre-wrap text-sm text-muted-foreground">
          {entry.description}
        </p>
      )}
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
        {entry.url && (
          <a
            href={entry.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 underline-offset-4 hover:underline"
          >
            <ExternalLink className="size-4" aria-hidden="true" /> Open
          </a>
        )}
        {entry.documentation_url && (
          <a
            href={entry.documentation_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 underline-offset-4 hover:underline"
          >
            <ExternalLink className="size-4" aria-hidden="true" /> How to use
          </a>
        )}
        {entry.owner_name &&
          (entry.owner_email ? (
            <a
              href={`mailto:${entry.owner_email}`}
              className="inline-flex items-center gap-1 underline-offset-4 hover:underline"
            >
              <Mail className="size-4" aria-hidden="true" /> {entry.owner_name}
            </a>
          ) : (
            <span className="text-muted-foreground">
              Contact: {entry.owner_name}
            </span>
          ))}
      </div>
    </article>
  )
}

/** Services marked for the catalog, grouped by category, for every user. */
export function ServiceCatalog() {
  const [search, setSearch] = useState("")
  const catalog = useQuery(
    assetsServiceCatalogOptions({ query: { q: search.trim() || undefined } }),
  )
  const groups = new Map<string, CatalogEntry[]>()
  for (const entry of catalog.data?.data ?? []) {
    const key = entry.catalog_category ?? "Other services"
    groups.set(key, [...(groups.get(key) ?? []), entry])
  }
  return (
    <div className="space-y-4">
      <div className="max-w-sm space-y-1">
        <Label htmlFor="catalog-search">Search</Label>
        <Input
          id="catalog-search"
          type="search"
          value={search}
          placeholder="Name or description"
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
      <QueryState
        pending={catalog.isPending}
        error={catalog.isError}
        loadingMessage="Loading the catalog…"
        errorMessage="Could not load the service catalog."
        onRetry={() => void catalog.refetch()}
      />
      {catalog.data &&
        (catalog.data.count === 0 ? (
          <EmptyState
            icon={LibraryBig}
            title={search ? "Nothing found" : "No services in the catalog yet"}
            description={
              search
                ? "No catalog service matches the search."
                : "Services appear here once they are marked “Show in the service catalog”."
            }
          />
        ) : (
          [...groups.entries()].map(([category, entries]) => (
            <section key={category} className="space-y-2">
              <h2 className="font-medium">{category}</h2>
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {entries.map((entry) => (
                  <Entry key={entry.id} entry={entry} />
                ))}
              </div>
            </section>
          ))
        ))}
    </div>
  )
}
