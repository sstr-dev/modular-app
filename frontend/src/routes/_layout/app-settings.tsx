import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect, useBlocker } from "@tanstack/react-router"
import { useState } from "react"
import { UsersService } from "@/client"
import { client } from "@/client/client.gen"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import type { AppSettings } from "@/hooks/useAppSettings"
import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/app-settings")({
  component: SettingsPage,
  staticData: { breadcrumb: "App settings" },
  beforeLoad: async () => {
    if (!(await UsersService.readUserMe()).data.is_superuser)
      throw redirect({ to: "/" })
  },
})

function SettingsPage() {
  const { user } = useAuth()
  const query = useQuery({
    queryKey: ["app-settings", user?.id],
    retry: false,
    refetchOnWindowFocus: false,
    enabled: !!user?.is_superuser,
    queryFn: async ({ signal }) =>
      (
        await client.request<{ 200: AppSettings }, unknown, true>({
          url: "/api/v1/app-settings",
          method: "GET",
          signal,
          timeout: 10000,
          security: [{ scheme: "bearer", type: "http" }],
          throwOnError: true,
        })
      ).data,
  })
  return (
    <div className="space-y-6">
      <PageHeader
        title="App settings"
        description="Application defaults and login options."
      />
      <QueryState
        pending={query.isPending}
        error={query.isError}
        loadingMessage="Loading app settings…"
        errorMessage="Unable to load app settings."
        onRetry={() => void query.refetch()}
      />
      {query.data && (
        <SettingsForm key={query.dataUpdatedAt} initial={query.data} />
      )}
    </div>
  )
}

function SettingsForm({ initial }: { initial: AppSettings }) {
  const [values, setValues] = useState(initial)
  const [dirty, setDirty] = useState(false)
  const { user } = useAuth()
  const cache = useQueryClient()
  useBlocker({
    shouldBlockFn: () =>
      dirty && !window.confirm("Discard unsaved app settings?"),
    enableBeforeUnload: dirty,
  })
  const mutation = useMutation({
    mutationFn: async () =>
      (
        await client.request<{ 200: AppSettings }, unknown, true>({
          url: "/api/v1/app-settings",
          method: "PUT",
          body: values,
          security: [{ scheme: "bearer", type: "http" }],
          headers: { "Content-Type": "application/json" },
          timeout: 10000,
          throwOnError: true,
        })
      ).data,
    onSuccess: (data) => {
      setDirty(false)
      cache.setQueryData(["app-settings", user?.id], data)
      void cache.invalidateQueries({ queryKey: ["app-settings-public"] })
      void cache.invalidateQueries({ queryKey: ["oidc-providers"] })
    },
  })
  function change<K extends keyof AppSettings>(key: K, value: AppSettings[K]) {
    setValues((previous) => ({ ...previous, [key]: value }))
    setDirty(true)
  }
  return (
    <form
      className="max-w-xl space-y-4"
      onSubmit={(event) => {
        event.preventDefault()
        mutation.mutate()
      }}
    >
      <fieldset disabled={mutation.isPending} className="space-y-4">
        {(
          [
            ["app_name", "App name", "text"],
            ["public_url", "Public URL", "url"],
            ["default_language", "Default language", "text"],
            ["default_timezone", "Default timezone", "text"],
          ] as const
        ).map(([key, label, type]) => (
          <div key={key} className="space-y-2">
            <Label htmlFor={key}>{label}</Label>
            <Input
              id={key}
              type={type}
              required={key !== "public_url"}
              value={values[key] ?? ""}
              onChange={(event) =>
                change(
                  key,
                  event.target.value || (key === "public_url" ? null : ""),
                )
              }
            />
          </div>
        ))}
        <div className="space-y-2">
          <Label htmlFor="auth-mode">Login mode</Label>
          <select
            id="auth-mode"
            className="w-full rounded-md border bg-background p-2"
            value={values.auth_mode}
            onChange={(event) =>
              change(
                "auth_mode",
                event.target.value as AppSettings["auth_mode"],
              )
            }
          >
            <option value="required">Required</option>
            <option value="optional">Optional (guest access)</option>
            <option value="disabled">Disabled (guest access)</option>
          </select>
        </div>
        {(
          [
            ["password_login_enabled", "Allow password login"],
            ["registration_enabled", "Allow registration"],
          ] as const
        ).map(([key, label]) => (
          <label key={key} className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={values[key]}
              onChange={(event) => change(key, event.target.checked)}
            />
            {label}
          </label>
        ))}
        <p className="text-sm text-muted-foreground">
          Administrator password login remains available. Guests cannot access
          private data. Registration requires password login.
        </p>
        <Button type="submit" disabled={!dirty}>
          Save settings
        </Button>
      </fieldset>
      {mutation.isError && (
        <p role="alert">
          Unable to save settings. Check the URL, language and timezone.
        </p>
      )}
    </form>
  )
}
