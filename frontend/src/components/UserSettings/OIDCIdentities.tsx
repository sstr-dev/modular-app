import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { isAxiosError } from "axios"
import { Link2, Unlink } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { type OIDCIdentityPublic, OidcService } from "@/client"
import {
  oidcListIdentitiesOptions,
  oidcListIdentitiesQueryKey,
  usersReadUserMeQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { sessionKeys } from "@/components/UserSettings/UserSessions"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import useAuth from "@/hooks/useAuth"
import { formatTimestamp } from "@/utils"

type Identity = OIDCIdentityPublic

function errorMessage(error: unknown) {
  return isAxiosError(error) && typeof error.response?.data?.detail === "string"
    ? error.response.data.detail
    : "Unable to update OIDC links. Please try again."
}

export default function OIDCIdentities() {
  const { user } = useAuth()
  const cache = useQueryClient()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const [message, setMessage] = useState("")
  const [error, setError] = useState("")
  const [completing, setCompleting] = useState(false)
  const started = useRef(false)
  const key = oidcListIdentitiesQueryKey()
  const query = useQuery({
    ...oidcListIdentitiesOptions({ timeout: 10000 }),
    enabled: !!user && !user.is_service_account,
    retry: false,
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
    void OidcService.completeLink({
      baseURL: window.location.origin,
      body: { code },
      withCredentials: true,
      timeout: 15000,
    })
      .then(() => {
        setMessage("OIDC account linked.")
        void cache.invalidateQueries({ queryKey: oidcListIdentitiesQueryKey() })
        void cache.invalidateQueries({ queryKey: usersReadUserMeQueryKey() })
      })
      .catch((failure) => setError(errorMessage(failure)))
      .finally(() => setCompleting(false))
  }, [cache, user])
  const link = useMutation({
    mutationFn: async (slug: string) =>
      (
        await OidcService.startLink({
          path: { slug },
          baseURL: window.location.origin,
          withCredentials: true,
          timeout: 15000,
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
        await OidcService.unlinkIdentity({
          path: { identity_id: identity.id },
          timeout: 10000,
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
      for (const sessions of sessionKeys)
        void cache.invalidateQueries({ queryKey: sessions })
      void cache.invalidateQueries({ queryKey: usersReadUserMeQueryKey() })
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
      {error && <ErrorNotice>{error}</ErrorNotice>}
      {message && <p role="status">{message}</p>}
      {query.data?.identities.length === 0 && <p>No OIDC accounts linked.</p>}
      {query.data?.identities.map((identity) => (
        <div
          key={identity.id}
          className={cardVariants({
            className: "flex items-center justify-between gap-4 p-4",
          })}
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
            onClick={async () => {
              if (
                await confirm({
                  title: "Unlink this account?",
                  description: "Sessions signed in with it will be ended.",
                  confirmLabel: "Unlink",
                  destructive: true,
                })
              ) {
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
