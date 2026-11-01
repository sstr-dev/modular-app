import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect, useBlocker } from "@tanstack/react-router"
import { Plus, Save, Trash2 } from "lucide-react"
import { useState } from "react"
import { UsersService } from "@/client"
import { client } from "@/client/client.gen"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import useAuth, { hasPermission } from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"

type Configuration = {
  enabled: boolean
  issuer_url: string | null
  client_id: string | null
  scopes: string
  button_text: string
  auto_create_users: boolean
  groups_claim: string
  group_role_mapping: Record<string, string[]>
  client_secret_set: boolean
  available_roles: { key: string; name: string }[]
}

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
  const { user, can } = useAuth()
  const query = useQuery({
    queryKey: ["oidc-settings", user?.id],
    enabled: can("oidc:read"),
    refetchOnWindowFocus: false,
    queryFn: async () =>
      (
        await client.request<{ 200: Configuration }, unknown, true>({
          url: "/api/v1/oidc/settings",
          method: "GET",
          security: [{ scheme: "bearer", type: "http" }],
          throwOnError: true,
        })
      ).data,
  })
  if (!can("oidc:read"))
    return <p>You do not have permission to view OIDC settings.</p>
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
      {query.data && (
        <OIDCForm
          key={`${user?.id}-${query.dataUpdatedAt}`}
          initial={query.data}
          writable={can("oidc:write")}
        />
      )}
    </div>
  )
}

function OIDCForm({
  initial,
  writable,
}: {
  initial: Configuration
  writable: boolean
}) {
  const { user } = useAuth()
  const cache = useQueryClient()
  const { showSuccessToast } = useCustomToast()
  const [values, setValues] = useState(initial)
  const [secret, setSecret] = useState("")
  const [clearSecret, setClearSecret] = useState(false)
  const [groups, setGroups] = useState(() =>
    Object.entries(initial.group_role_mapping).map(([group, roles]) => ({
      id: crypto.randomUUID(),
      group,
      roles,
    })),
  )
  const [dirty, setDirty] = useState(false)
  const [error, setError] = useState("")
  useBlocker({
    shouldBlockFn: () =>
      dirty && !window.confirm("Discard unsaved OIDC settings?"),
    enableBeforeUnload: dirty,
  })
  const mutation = useMutation({
    mutationFn: async () => {
      const mapping: Record<string, string[]> = Object.create(null)
      for (const row of groups) {
        if (!row.group.trim() || !row.roles.length)
          throw new Error("Each group needs a name and at least one role.")
        if (row.group in mapping)
          throw new Error("Each external group can only appear once.")
        mapping[row.group] = row.roles
      }
      const {
        client_secret_set: _secretSet,
        available_roles: _roles,
        ...configuration
      } = values
      return (
        await client.request<{ 200: Configuration }, unknown, true>({
          url: "/api/v1/oidc/settings",
          method: "PUT",
          body: {
            ...configuration,
            group_role_mapping: mapping,
            ...(secret ? { client_secret: secret } : {}),
            clear_client_secret: clearSecret,
          },
          headers: { "Content-Type": "application/json" },
          security: [{ scheme: "bearer", type: "http" }],
          throwOnError: true,
        })
      ).data
    },
    onSuccess: (data) => {
      setDirty(false)
      setSecret("")
      setClearSecret(false)
      cache.setQueryData(["oidc-settings", user?.id], data)
      showSuccessToast("OIDC settings saved")
    },
    onError: (failure: unknown) => {
      if (failure instanceof Error) setError(failure.message)
      else if (
        failure &&
        typeof failure === "object" &&
        "detail" in failure &&
        typeof failure.detail === "string"
      )
        setError(failure.detail)
      else
        setError(
          "Unable to save. Check the provider URL, scopes, group mappings and your permissions.",
        )
    },
  })
  function update<K extends keyof Configuration>(
    key: K,
    value: Configuration[K],
  ) {
    setValues((previous) => ({ ...previous, [key]: value }))
    setDirty(true)
  }
  return (
    <form
      className="max-w-3xl space-y-6"
      onSubmit={(event) => {
        event.preventDefault()
        setError("")
        mutation.mutate()
      }}
    >
      {!writable && (
        <p className="text-sm text-muted-foreground">
          Read-only access. Editing requires OIDC write permission.
        </p>
      )}
      <fieldset
        disabled={!writable || mutation.isPending}
        className="space-y-6 disabled:opacity-70"
      >
        <section className="space-y-4 rounded-lg border p-5">
          <h2 className="font-semibold">Identity provider</h2>
          <div className="flex items-center gap-2">
            <Checkbox
              id="oidc-enabled"
              checked={values.enabled}
              onCheckedChange={(value) => update("enabled", value === true)}
            />
            <Label htmlFor="oidc-enabled">Enable OIDC</Label>
          </div>
          <div className="space-y-2">
            <Label htmlFor="oidc-issuer">Issuer URL</Label>
            <Input
              id="oidc-issuer"
              type="url"
              maxLength={500}
              required={values.enabled}
              value={values.issuer_url ?? ""}
              onChange={(event) =>
                update("issuer_url", event.target.value || null)
              }
              placeholder="https://identity.example.com/realms/company"
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="oidc-client">Client ID</Label>
            <Input
              id="oidc-client"
              maxLength={255}
              required={values.enabled}
              value={values.client_id ?? ""}
              onChange={(event) =>
                update("client_id", event.target.value || null)
              }
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="oidc-secret">Client secret</Label>
            <Input
              id="oidc-secret"
              type="password"
              autoComplete="new-password"
              disabled={clearSecret}
              value={secret}
              onChange={(event) => {
                setSecret(event.target.value)
                setDirty(true)
              }}
            />
            <p className="text-xs text-muted-foreground">
              {initial.client_secret_set
                ? "A secret is stored. Leave blank to keep it."
                : "No client secret stored."}
            </p>
          </div>
          {initial.client_secret_set && (
            <div className="flex items-center gap-2">
              <Checkbox
                id="oidc-clear-secret"
                checked={clearSecret}
                onCheckedChange={(value) => {
                  setClearSecret(value === true)
                  setSecret("")
                  setDirty(true)
                }}
              />
              <Label htmlFor="oidc-clear-secret">
                Remove stored client secret
              </Label>
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="oidc-scopes">Scopes</Label>
              <Input
                id="oidc-scopes"
                required
                maxLength={500}
                value={values.scopes}
                onChange={(event) => update("scopes", event.target.value)}
              />
              <p className="text-xs text-muted-foreground">
                Space-separated; must include openid.
              </p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="oidc-button">Login button text</Label>
              <Input
                id="oidc-button"
                required
                maxLength={100}
                value={values.button_text}
                onChange={(event) => update("button_text", event.target.value)}
              />
            </div>
          </div>
        </section>
        <section className="space-y-4 rounded-lg border p-5">
          <h2 className="font-semibold">Users and groups</h2>
          <div className="flex items-center gap-2">
            <Checkbox
              id="oidc-create"
              checked={values.auto_create_users}
              onCheckedChange={(value) =>
                update("auto_create_users", value === true)
              }
            />
            <Label htmlFor="oidc-create">
              Automatically create users on first sign-in
            </Label>
          </div>
          <div className="space-y-2">
            <Label htmlFor="oidc-claim">Groups claim</Label>
            <Input
              id="oidc-claim"
              required
              maxLength={255}
              value={values.groups_claim}
              onChange={(event) => update("groups_claim", event.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              Name of the provider claim containing group names.
            </p>
          </div>
          <h3 className="text-sm font-medium">Group mappings</h3>
          {groups.length === 0 && (
            <p className="text-sm text-muted-foreground">
              No group mappings configured.
            </p>
          )}
          {groups.map((row, index) => (
            <div key={row.id} className="space-y-3 rounded-md border p-3">
              <div className="flex items-end gap-2">
                <div className="flex-1 space-y-2">
                  <Label htmlFor={`group-${row.id}`}>
                    External group {index + 1}
                  </Label>
                  <Input
                    id={`group-${row.id}`}
                    required
                    value={row.group}
                    onChange={(event) => {
                      setGroups((rows) =>
                        rows.map((item) =>
                          item.id === row.id
                            ? { ...item, group: event.target.value }
                            : item,
                        ),
                      )
                      setDirty(true)
                    }}
                  />
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  aria-label={`Remove group ${index + 1}`}
                  onClick={() => {
                    setGroups((rows) =>
                      rows.filter((item) => item.id !== row.id),
                    )
                    setDirty(true)
                  }}
                >
                  <Trash2 aria-hidden="true" className="size-4" />
                </Button>
              </div>
              <fieldset
                className="flex flex-wrap gap-4"
                aria-label={`Roles for group ${index + 1}`}
              >
                {initial.available_roles.map((role) => (
                  <div key={role.key} className="flex items-center gap-2">
                    <Checkbox
                      id={`${row.id}-${role.key}`}
                      checked={row.roles.includes(role.key)}
                      onCheckedChange={(checked) => {
                        setGroups((rows) =>
                          rows.map((item) =>
                            item.id === row.id
                              ? {
                                  ...item,
                                  roles:
                                    checked === true
                                      ? [...item.roles, role.key]
                                      : item.roles.filter(
                                          (key) => key !== role.key,
                                        ),
                                }
                              : item,
                          ),
                        )
                        setDirty(true)
                      }}
                    />
                    <Label htmlFor={`${row.id}-${role.key}`}>{role.name}</Label>
                  </div>
                ))}
              </fieldset>
            </div>
          ))}
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setGroups((rows) => [
                ...rows,
                { id: crypto.randomUUID(), group: "", roles: [] },
              ])
              setDirty(true)
            }}
          >
            <Plus aria-hidden="true" className="size-4" />
            Add group mapping
          </Button>
        </section>
      </fieldset>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {writable && (
        <Button type="submit" disabled={!dirty || mutation.isPending}>
          <Save aria-hidden="true" className="size-4" />
          {mutation.isPending ? "Saving…" : "Save settings"}
        </Button>
      )}
    </form>
  )
}
