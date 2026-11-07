import { useQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { KeyRound, Plus } from "lucide-react"
import { useState } from "react"
import { type OIDCPublic, UsersService } from "@/client"
import { oidcListProvidersOptions } from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { AccessNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { OidcProviderForm } from "@/components/Oidc/OidcProviderForm"
import { newProvider } from "@/components/Oidc/schema"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import useAuth, { hasPermission } from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/oidc")({
  staticData: { breadcrumb: "OIDC / SSO" },
  component: OIDCPage,
  beforeLoad: async () => {
    const { data } = await UsersService.readUserMe()
    if (!hasPermission(data, "oidc:read")) throw redirect({ to: "/" })
  },
  head: () => ({ meta: [{ title: "OIDC / SSO settings" }] }),
})

function OIDCPage() {
  const { can } = useAuth()
  const [selected, setSelected] = useState<OIDCPublic | null>(null)
  const query = useQuery({
    ...oidcListProvidersOptions({ timeout: 10000 }),
    enabled: can("oidc:read"),
    refetchOnWindowFocus: false,
    retry: false,
  })
  if (!can("oidc:read"))
    return (
      <AccessNotice>
        You do not have permission to view OIDC settings.
      </AccessNotice>
    )
  return (
    <div className="space-y-6">
      <PageHeader
        title="OIDC / SSO"
        description="Configure your identity provider and group-to-role mappings."
      />
      <QueryState
        pending={query.isPending}
        error={query.isError}
        loadingMessage="Loading OIDC settings…"
        errorMessage="Unable to load OIDC settings."
        onRetry={() => void query.refetch()}
      />
      {selected ? (
        <OidcProviderForm
          key={`${selected.id}-${JSON.stringify(selected)}`}
          provider={selected}
          writable={can("oidc:write")}
          onClose={() => setSelected(null)}
          onSaved={setSelected}
        />
      ) : (
        query.data && (
          <div className="space-y-4">
            {can("oidc:write") && (
              <Button
                onClick={() =>
                  setSelected(
                    newProvider({
                      callback_url: query.data.callback_url_template,
                      available_roles: query.data.available_roles,
                    }),
                  )
                }
              >
                <Plus className="size-4" />
                New provider
              </Button>
            )}
            {query.data.providers.length === 0 && (
              <EmptyState
                icon={KeyRound}
                title="No OIDC providers configured"
                description="Add a provider to offer single sign-on on the login page."
              />
            )}
            {query.data.providers.map((provider) => (
              <div
                key={provider.id}
                className={cardVariants({
                  className: "flex items-center justify-between gap-4 p-4",
                })}
              >
                <div>
                  <p className="font-medium">{provider.button_text}</p>
                  <p className="text-sm text-muted-foreground">
                    {provider.issuer_url || "Issuer not configured"}
                  </p>
                  <p className="text-sm">
                    {provider.enabled ? "Enabled" : "Disabled"} · #{provider.id}
                  </p>
                </div>
                <Button variant="outline" onClick={() => setSelected(provider)}>
                  {can("oidc:write") ? "Edit" : "View"}
                </Button>
              </div>
            ))}
          </div>
        )
      )}
    </div>
  )
}
