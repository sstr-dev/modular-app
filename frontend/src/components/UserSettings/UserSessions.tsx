import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { LogOut, Monitor, RefreshCw } from "lucide-react"
import { useState } from "react"
import { LoginService, type UserSessionPublic, UsersService } from "@/client"
import {
  loginReadSessionsQueryKey,
  usersReadUserSessionsQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { ErrorNotice } from "@/components/Common/Notice"
import { QueryState } from "@/components/Common/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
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
import { allOf } from "@/lib/queryKeys"
import { formatTimestamp } from "@/utils"

type UserSession = UserSessionPublic

/** Matches every cached session list (own and per-user). */
export const sessionKeys = [
  allOf(loginReadSessionsQueryKey),
  allOf(usersReadUserSessionsQueryKey),
]

export default function UserSessions({ userId }: { userId?: string }) {
  const { user } = useAuth()
  const cache = useQueryClient()
  const navigate = useNavigate()
  const { showSuccessToast } = useCustomToast()
  const [selected, setSelected] = useState<UserSession | null>(null)
  // Own sessions or (for superusers) another user's sessions.
  const queryKey = userId
    ? usersReadUserSessionsQueryKey({ path: { user_id: userId } })
    : loginReadSessionsQueryKey()
  const sessions = useQuery({
    queryKey,
    enabled: !!user?.id && (!userId || user.is_superuser),
    refetchInterval: 60000,
    queryFn: async ({ signal }) =>
      (userId
        ? await UsersService.readUserSessions({
            path: { user_id: userId },
            signal,
          })
        : await LoginService.readSessions({ signal })
      ).data,
  })
  const revoke = useMutation({
    mutationFn: async (session: UserSession) => {
      if (userId)
        await UsersService.revokeUserSession({
          path: { user_id: userId, session_id: session.id },
        })
      else
        await LoginService.revokeSession({ path: { session_id: session.id } })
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
        for (const key of sessionKeys)
          void cache.invalidateQueries({ queryKey: key })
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
        skeleton="table"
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
            className={cardVariants({ className: "min-w-0 space-y-4 p-5" })}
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
            <ErrorNotice>
              Unable to end the session. Please try again.
            </ErrorNotice>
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
