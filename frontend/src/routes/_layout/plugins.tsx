import { useQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Code, Plug, RefreshCw, SearchX } from "lucide-react"
import { useState } from "react"

import { UsersService } from "@/client"
import { pluginsListPluginsOptions } from "@/client/@tanstack/react-query.gen"
import { LiveFeedback } from "@/components/Common/DetailPanel"
import { EmptyState } from "@/components/Common/EmptyState"
import { AccessNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { SavedFilters, useSavedFilters } from "@/components/Common/SavedFilters"
import { PluginDetails } from "@/components/Plugins/PluginDetails"
import { PluginInstallation } from "@/components/Plugins/PluginInstallation"
import { PluginStatusBadge } from "@/components/Plugins/PluginStatusBadge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/plugins")({
  staticData: { breadcrumb: "Plugins" },
  component: Plugins,
  beforeLoad: async () => {
    const { data } = await UsersService.readUserMe()
    if (!data.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Plugins" }],
  }),
})

function Plugins() {
  const { user } = useAuth()
  const savedFilters = useSavedFilters("plugins", user?.id, {
    search: "",
    status: "",
  })
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const plugins = useQuery({
    ...pluginsListPluginsOptions(),
    enabled: !!user?.is_superuser,
    // Actions refresh the list themselves; polling only picks up packages
    // added to the plugin folder.
    refetchInterval: 30000,
  })
  const selected = plugins.data?.data.find((plugin) => plugin.id === selectedId)
  const visible =
    plugins.data?.data.filter(
      (plugin) =>
        (!savedFilters.filters.status ||
          plugin.status === savedFilters.filters.status) &&
        `${plugin.name} ${plugin.id} ${plugin.description}`
          .toLowerCase()
          .includes(savedFilters.filters.search.toLowerCase()),
    ) ?? []
  if (!user?.is_superuser)
    return <AccessNotice>Only superusers can manage plugins.</AccessNotice>
  return (
    <div className="space-y-6">
      <PageHeader
        title={
          <>
            <Plug className="size-6" />
            Plugins
          </>
        }
        description="Install, configure and control extensions."
        actions={
          <Button
            variant="outline"
            onClick={() => void plugins.refetch()}
            disabled={plugins.isFetching}
          >
            <RefreshCw className="size-4" />
            Refresh
          </Button>
        }
      />
      <PluginInstallation />
      <div className="flex flex-wrap gap-2">
        <Input
          aria-label="Search plugins"
          placeholder="Search plugins…"
          className="max-w-sm"
          value={savedFilters.filters.search}
          onChange={(event) =>
            savedFilters.setFilters({
              ...savedFilters.filters,
              search: event.target.value,
            })
          }
        />
        <NativeSelect
          aria-label="Plugin status"
          wrapperClassName="w-auto"
          value={savedFilters.filters.status}
          onChange={(event) =>
            savedFilters.setFilters({
              ...savedFilters.filters,
              status: event.target.value,
            })
          }
        >
          <option value="">All statuses</option>
          <option value="running">Running</option>
          <option value="disabled">Disabled</option>
          <option value="error">Error</option>
        </NativeSelect>
      </div>
      <SavedFilters key={user?.id} state={savedFilters} />
      <LiveFeedback
        updatedAt={plugins.dataUpdatedAt}
        fetching={plugins.isFetching}
        error={plugins.isError}
        interval={30}
      />
      <QueryState
        pending={plugins.isPending}
        error={plugins.isError}
        loadingMessage="Loading plugins…"
        skeleton="table"
        errorMessage="Unable to load plugins."
        onRetry={() => void plugins.refetch()}
      />
      {plugins.data?.count === 0 && (
        <EmptyState
          icon={Plug}
          title="No plugins installed"
          description="Upload a plugin ZIP or place a package in the configured plugin folder."
        />
      )}
      {!!plugins.data?.count && visible.length === 0 && (
        <EmptyState
          compact
          icon={SearchX}
          title="No plugins match these filters"
        />
      )}
      {selected && (
        <PluginDetails
          key={selected.id}
          plugin={selected}
          onClose={() => setSelectedId(null)}
        />
      )}
      <div className="grid items-start gap-6 xl:grid-cols-2">
        {visible.map((plugin) => (
          <button
            type="button"
            key={plugin.id}
            className={cardVariants({
              interactive: true,
              className: "space-y-2 p-5 text-left",
            })}
            onClick={() => setSelectedId(plugin.id)}
            aria-label={`Open ${plugin.name} details`}
          >
            <h2 className="font-semibold">{plugin.name}</h2>
            <div className="flex flex-wrap gap-2">
              <PluginStatusBadge status={plugin.status} />
              {plugin.source === "development" && (
                <Badge variant="outline" title="Loaded from PLUGINS_DEV_DIR">
                  <Code />
                  Development
                </Badge>
              )}
            </div>
            <p className="text-sm text-muted-foreground">
              {plugin.description}
            </p>
            <span className="text-xs">Version {plugin.version}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
