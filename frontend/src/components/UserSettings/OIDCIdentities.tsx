import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { isAxiosError } from "axios"
import { Link2, Unlink } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { client } from "@/client/client.gen"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import useAuth from "@/hooks/useAuth"
import { formatTimestamp } from "@/utils"

type Identity = {
  id: string
  issuer: string
  email: string | null
  email_verified: boolean
  created_at: string
  last_used_at: string | null
  can_unlink: boolean
}
type Identities = {
  identities: Identity[]
  providers: { slug: string; button_text: string }[]
}
const security = [{ scheme: "bearer", type: "http" }] as const

function errorMessage(error: unknown) {
  return isAxiosError(error) && typeof error.response?.data?.detail === "string"
    ? error.response.data.detail
    : "Unable to update OIDC links. Please try again."
}

export default function OIDCIdentities() {
  const { user } = useAuth()
  const cache = useQueryClient()
  const navigate = useNavigate()
  const [message, setMessage] = useState("")
  const [error, setError] = useState("")
  const [completing, setCompleting] = useState(false)
  const started = useRef(false)
  const key = ["oidc-identities", user?.id]
  const query = useQuery({
    queryKey: key,
    enabled: !!user && !user.is_service_account,
    retry: false,
    queryFn: async ({ signal }) =>
      (
        await client.request<{ 200: Identities }, unknown, true>({
          url: "/api/v1/oidc/identities",
          method: "GET",
          signal,
          timeout: 10000,
          security: [...security],
          throwOnError: true,
        })
      ).data,
  })
  useEffect(() => {
    if (started.current || !user) return
    started.current = true
    const fragment = new URLSearchParams(window.location.hash.slice(1))
    const code = fragment.get("oidc_link")
    if (!code && !fragment.has("oidc_error")) return
    window.history.replaceState(
      window.history.state,
      "",
      window.location.pathname + window.location.search,
    )
    if (!code) {
      setError("Provider authentication failed. Please start again.")
      return
    }
    setCompleting(true)
    void client
      .request({
        url: "/api/v1/oidc/identities/link/complete",
        baseURL: window.location.origin,
        method: "POST",
        body: { code },
        headers: { "Content-Type": "application/json" },
        withCredentials: true,
        security: [...security],
        timeout: 15000,
        throwOnError: true,
      })
      .then(() => {
        setMessage("OIDC account linked.")
        void cache.invalidateQueries({ queryKey: ["oidc-identities", user.id] })
        void cache.invalidateQueries({ queryKey: ["currentUser"] })
      })
      .catch((failure) => setError(errorMessage(failure)))
      .finally(() => setCompleting(false))
  }, [cache, user])
  const link = useMutation({
    mutationFn: async (slug: string) =>
      (
        await client.request<
          { 200: { authorization_url: string } },
          unknown,
          true
        >({
          url: `/api/v1/oidc/${encodeURIComponent(slug)}/link`,
          baseURL: window.location.origin,
          method: "POST",
          security: [...security],
          withCredentials: true,
          timeout: 15000,
          throwOnError: true,
        })
      ).data,
    onSuccess: (data) => {
      window.location.assign(data.authorization_url)
    },
    onError: (failure) => setError(errorMessage(failure)),
  })
  const unlink = useMutation({
    mutationFn: async (identity: Identity) =>
      (
        await client.request<
          { 200: { current_session_revoked: boolean } },
          unknown,
          true
        >({
          url: `/api/v1/oidc/identities/${identity.id}`,
          method: "DELETE",
          security: [...security],
          timeout: 10000,
          throwOnError: true,
        })
      ).data,
    onSuccess: (data) => {
      if (data.current_session_revoked) {
        localStorage.removeItem("access_token")
        cache.clear()
        void navigate({ to: "/login" })
        return
      }
      setMessage("OIDC account unlinked. Its sessions have been ended.")
      void cache.invalidateQueries({ queryKey: key })
      void cache.invalidateQueries({ queryKey: ["user-sessions"] })
      void cache.invalidateQueries({ queryKey: ["currentUser"] })
    },
    onError: (failure) => setError(errorMessage(failure)),
  })
  const busy = completing || link.isPending || unlink.isPending
  return (
    <section className="max-w-3xl space-y-4">
      <h2 className="text-xl font-semibold">Linked OIDC accounts</h2>
      <p className="text-sm text-muted-foreground">
        Connect an identity provider to your current account. Keep at least one
        usable login method. Unlinking ends sessions created through that
        identity.
      </p>
      <QueryState
        pending={query.isPending || completing}
        error={query.isError}
        loadingMessage={
          completing
            ? "Completing account linking…"
            : "Loading linked accounts…"
        }
        errorMessage="Unable to load linked accounts."
        onRetry={() => void query.refetch()}
      />
      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
      {message && <p role="status">{message}</p>}
      {query.data?.identities.length === 0 && <p>No OIDC accounts linked.</p>}
      {query.data?.identities.map((identity) => (
        <div
          key={identity.id}
          className="flex items-center justify-between gap-4 rounded-lg border p-4"
        >
          <div className="min-w-0 space-y-1">
            <p className="break-all font-medium">{identity.issuer}</p>
            {identity.email && (
              <p>
                {identity.email}
                {identity.email_verified ? " · Verified" : ""}
              </p>
            )}
            <p className="text-sm text-muted-foreground">
              Last login:{" "}
              {identity.last_used_at
                ? formatTimestamp(identity.last_used_at)
                : "Not used yet"}
            </p>
            {!identity.can_unlink && (
              <p className="text-sm text-muted-foreground">
                Your last usable login method.
              </p>
            )}
          </div>
          <Button
            variant="outline"
            disabled={busy || !identity.can_unlink}
            onClick={() => {
              if (window.confirm("Unlink this account and end its sessions?")) {
                setError("")
                setMessage("")
                unlink.mutate(identity)
              }
            }}
          >
            <Unlink className="size-4" />
            Unlink
          </Button>
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        {query.data?.providers.map((provider) => (
          <Button
            key={provider.slug}
            disabled={busy}
            onClick={() => {
              setError("")
              setMessage("")
              link.mutate(provider.slug)
            }}
          >
            <Link2 className="size-4" />
            Link {provider.button_text}
          </Button>
        ))}
      </div>
    </section>
  )
}
