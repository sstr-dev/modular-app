import { cardVariants } from "@/components/ui/card"

export function IntegrationGuide() {
  return (
    <section
      className={cardVariants({ className: "p-6" })}
      aria-labelledby="api-key-usage"
    >
      <h2 id="api-key-usage" className="text-lg font-semibold">
        Using an API key
      </h2>
      <p className="mt-2 text-sm text-muted-foreground">
        Send the key in the <code>X-API-Key</code> request header when
        connecting an integration to this app. Read-only keys can retrieve data;
        read-write keys can also make changes. Requests must originate from an
        allowed IP address.
      </p>
    </section>
  )
}
