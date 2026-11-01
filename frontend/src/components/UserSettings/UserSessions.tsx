import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { LogOut, Monitor, RefreshCw } from "lucide-react"
import { useState } from "react"
import { client } from "@/client/client.gen"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { formatTimestamp } from "@/utils"

type UserSession = {
  id: string
  created_at: string
  last_used_at: string | null
  expires_at: string
  user_agent: string | null
  ip_address: string | null
  name: string | null
  current: boolean
}

export default function UserSessions({ userId }: { userId?: string }) {
  const { user } = useAuth()
  const cache = useQueryClient()
  const navigate = useNavigate()
  const { showSuccessToast } = useCustomToast()
  const [selected, setSelected] = useState<UserSession | null>(null)
  const queryKey = ["user-sessions", user?.id, userId ?? user?.id]
  const endpoint = userId
    ? `/api/v1/users/${userId}/sessions`
    : "/api/v1/login/sessions"
  const sessions = useQuery({
    queryKey,
    enabled: !!user?.id && (!userId || user.is_superuser),
    refetchInterval: 60000,
    queryFn: async ({ signal }) =>
      (
        await client.get<{ 200: UserSession[] }, unknown, true>({
          url: endpoint,
          signal,
          security: [{ scheme: "bearer", type: "http" }],
          throwOnError: true,
        })
      ).data,
  })
  const revoke = useMutation({
    mutationFn: async (session: UserSession) => {
      await client.delete({
        url: `${endpoint}/${session.id}`,
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      })
    },
    onSuccess: async (_, session) => {
      setSelected(null)
      if (session.current) {
        localStorage.removeItem("access_token")
        cache.clear()
        await navigate({ to: "/login" })
      } else {
        await cache.cancelQueries({ queryKey, exact: true })
        cache.setQueryData<UserSession[]>(queryKey, (rows) =>
          rows?.filter((row) => row.id !== session.id),
        )
        showSuccessToast("Session ended")
        void cache.invalidateQueries({ queryKey: ["user-sessions", user?.id] })
      }
    },
  })
  return (
    <section className="space-y-4 pt-4" aria-label="Active sessions">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold">Active sessions</h2>
          <p className="text-sm text-muted-foreground">
            {userId
              ? "Review this user’s signed-in devices and end individual sessions."
              : "Review your signed-in devices and end sessions you no longer need."}
          </p>
        </div>
        <Button
          variant="outline"
          disabled={sessions.isFetching}
          onClick={() => void sessions.refetch()}
        >
          <RefreshCw
            aria-hidden="true"
            className={`size-4 ${sessions.isFetching ? "animate-spin" : ""}`}
          />
          Refresh
        </Button>
      </div>
      <QueryState
        pending={sessions.isPending}
        error={sessions.isError}
        loadingMessage="Loading sessions…"
        errorMessage="Unable to load sessions."
        onRetry={() => void sessions.refetch()}
      />
      {sessions.data?.length === 0 && (
        <p className="text-sm text-muted-foreground">No active sessions.</p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {sessions.data?.map((session) => (
          <article
            key={session.id}
            className="min-w-0 space-y-4 rounded-lg border bg-card p-5"
          >
            <div className="flex flex-wrap items-center gap-2">
              <Monitor
                aria-hidden="true"
                className="size-4 shrink-0 text-muted-foreground"
              />
              <h3 className="break-words font-semibold">
                {session.name || "Browser session"}
              </h3>
              {session.current && (
                <Badge variant="secondary">Current session</Badge>
              )}
            </div>
            <p className="break-words text-xs text-muted-foreground">
              {session.user_agent || "Unknown browser or device"}
            </p>
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              {[
                ["IP address", session.ip_address || "—"],
                ["Signed in", formatTimestamp(session.created_at)],
                ["Last activity", formatTimestamp(session.last_used_at)],
                ["Expires", formatTimestamp(session.expires_at)],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt className="text-xs text-muted-foreground">{label}</dt>
                  <dd className="break-words">{value}</dd>
                </div>
              ))}
            </dl>
            <Button
              variant="outline"
              disabled={revoke.isPending}
              onClick={() => {
                revoke.reset()
                setSelected(session)
              }}
            >
              <LogOut aria-hidden="true" className="size-4" />
              {session.current ? "Sign out of this session" : "End session"}
            </Button>
          </article>
        ))}
      </div>
      <Dialog
        open={selected !== null}
        onOpenChange={(open) => {
          if (!open && !revoke.isPending) setSelected(null)
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>End session?</DialogTitle>
            <DialogDescription>
              {selected?.current
                ? "You will be signed out of this browser."
                : "This device will need to sign in again to access your account."}
            </DialogDescription>
          </DialogHeader>
          {revoke.isError && (
            <p role="alert" className="text-sm text-destructive">
              Unable to end the session. Please try again.
            </p>
          )}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={revoke.isPending}
              onClick={() => setSelected(null)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={revoke.isPending || !selected}
              onClick={() => {
                if (selected) revoke.mutate(selected)
              }}
            >
              {revoke.isPending ? "Ending…" : "Confirm"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
