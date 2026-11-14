import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { useState } from "react"
import { SettingsService, UsersService } from "@/client"
import {
  oidcListProvidersQueryKey,
  settingsGetSettingsOptions,
  settingsGetSettingsQueryKey,
  settingsListSectionsOptions,
  settingsPublicInfoQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { ErrorNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { CostPrices } from "@/components/Printers/Costs/CostPrices"
import { ModuleSettingsForm } from "@/components/Settings/ModuleSettings"
import { StorageStatus } from "@/components/Settings/StorageStatus"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import type { AppSettings } from "@/hooks/useAppSettings"
import useAuth from "@/hooks/useAuth"
import { useUnsavedChanges } from "@/hooks/useUnsavedChanges"
import { allOf } from "@/lib/queryKeys"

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
    ...settingsGetSettingsOptions({ timeout: 10000 }),
    retry: false,
    refetchOnWindowFocus: false,
    enabled: !!user?.is_superuser,
  })
  const modules = useQuery({
    ...settingsListSectionsOptions({ timeout: 10000 }),
    retry: false,
    refetchOnWindowFocus: false,
    enabled: !!user?.is_superuser,
  })
  return (
    <div className="space-y-6">
      <PageHeader
        title="App settings"
        description="Application defaults, login options and module integrations."
      />
      <Tabs defaultValue="general">
        <TabsList className="h-auto flex-wrap">
          <TabsTrigger value="general">General</TabsTrigger>
          {modules.data?.map((section) => (
            <TabsTrigger key={section.key} value={section.key}>
              {section.label}
            </TabsTrigger>
          ))}
          <TabsTrigger value="costs">Costs</TabsTrigger>
          <TabsTrigger value="storage">Storage</TabsTrigger>
        </TabsList>
        <TabsContent value="general" className="pt-4">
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
          {modules.isError && (
            <ErrorNotice>Unable to load module settings.</ErrorNotice>
          )}
        </TabsContent>
        {modules.data?.map((section) => (
          <TabsContent key={section.key} value={section.key} className="pt-4">
            <ModuleSettingsForm
              key={section.updated_at ?? "unsaved"}
              section={section}
            />
          </TabsContent>
        ))}
        <TabsContent value="costs" className="pt-4">
          <CostPrices />
        </TabsContent>
        <TabsContent value="storage" className="pt-4">
          <StorageStatus />
        </TabsContent>
      </Tabs>
    </div>
  )
}

function SettingsForm({ initial }: { initial: AppSettings }) {
  const [values, setValues] = useState(initial)
  const [dirty, setDirty] = useState(false)
  const cache = useQueryClient()
  useUnsavedChanges(dirty, "app settings")
  const mutation = useMutation({
    mutationFn: async () =>
      (
        await SettingsService.updateSettings({
          body: values,
          timeout: 10000,
        })
      ).data,
    onSuccess: (data) => {
      setDirty(false)
      cache.setQueryData(settingsGetSettingsQueryKey(), data)
      void cache.invalidateQueries({
        queryKey: allOf(settingsPublicInfoQueryKey),
      })
      void cache.invalidateQueries({ queryKey: oidcListProvidersQueryKey() })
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
          <NativeSelect
            id="auth-mode"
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
          </NativeSelect>
        </div>
        {(
          [
            ["password_login_enabled", "Allow password login"],
            ["registration_enabled", "Allow registration"],
          ] as const
        ).map(([key, label]) => (
          <div key={key} className="flex items-center gap-2">
            <Checkbox
              id={`app-setting-${key}`}
              checked={values[key]}
              onCheckedChange={(checked) => change(key, checked === true)}
            />
            <Label htmlFor={`app-setting-${key}`} className="font-normal">
              {label}
            </Label>
          </div>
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
        <ErrorNotice>
          Unable to save settings. Check the URL, language and timezone.
        </ErrorNotice>
      )}
    </form>
  )
}
