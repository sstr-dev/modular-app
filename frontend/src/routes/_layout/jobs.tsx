import { useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { useState } from "react"
import { JobsService, type RulePublic, UsersService } from "@/client"
import { jobsListHandlersQueryKey } from "@/client/@tanstack/react-query.gen"
import { AccessNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import { EventRules } from "@/components/Jobs/EventRules"
import { JobDetails } from "@/components/Jobs/JobDetails"
import { JobEditor } from "@/components/Jobs/JobEditor"
import { JobHistory } from "@/components/Jobs/JobHistory"
import { jobKeys } from "@/components/Jobs/queryKeys"
import { Schedules } from "@/components/Jobs/Schedules"
import { Button } from "@/components/ui/button"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"
import { invalidate } from "@/lib/queryKeys"

export const Route = createFileRoute("/_layout/jobs")({
  component: Jobs,
  staticData: { breadcrumb: "Jobs" },
  beforeLoad: async () => {
    const { data } = await UsersService.readUserMe()
    if (!data.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Jobs" }],
  }),
})

function Jobs() {
  const { user } = useAuth()
  const allowed = !!user?.is_superuser
  const cache = useQueryClient()
  const [page, setPage] = useState(0)
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null)
  const [editor, setEditor] = useState<{
    mode: "job" | "rule"
    rule?: RulePublic
  } | null>(null)
  const refresh = () => invalidate(cache, jobKeys)
  const choices = useQuery({
    // Handlers and events together; invalidated with the handler list.
    queryKey: [...jobsListHandlersQueryKey(), "with-events"],
    queryFn: async ({ signal }) => {
      const [handlers, events] = await Promise.all([
        JobsService.listHandlers({ signal }),
        JobsService.listEvents({ signal }),
      ])
      return { handlers: handlers.data, events: events.data }
    },
    enabled: allowed,
  })
  const handlers = choices.data?.handlers ?? []
  const events = choices.data?.events ?? []
  if (!allowed)
    return <AccessNotice>Only superusers can manage jobs.</AccessNotice>
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Jobs"
        description="Follow background jobs and manage event-triggered integrations."
        actions={
          <Button variant="outline" onClick={() => void refresh()}>
            Refresh
          </Button>
        }
      />
      <QueryState
        pending={choices.isPending}
        error={choices.isError}
        loadingMessage="Loading handlers…"
        errorMessage="Unable to load handlers and events."
        onRetry={() => void choices.refetch()}
      />
      <Tabs defaultValue="history">
        <TabsList>
          <TabsTrigger value="history">Job history</TabsTrigger>
          <TabsTrigger value="rules">Event rules</TabsTrigger>
          <TabsTrigger value="schedules">Schedules</TabsTrigger>
        </TabsList>
        <TabsContent value="history" className="space-y-4">
          <JobHistory
            page={page}
            onPageChange={setPage}
            canCreate={handlers.length > 0}
            onCreate={() => setEditor({ mode: "job" })}
            onSelectJob={setSelectedJobId}
          />
        </TabsContent>
        <TabsContent value="rules" className="space-y-4">
          <EventRules
            canCreate={events.length > 0 && handlers.length > 0}
            onEdit={(rule) => setEditor({ mode: "rule", rule })}
          />
        </TabsContent>
        <TabsContent value="schedules">
          <Schedules handlers={handlers} onSelectJob={setSelectedJobId} />
        </TabsContent>
      </Tabs>
      <JobDetails
        jobId={selectedJobId}
        onClose={() => setSelectedJobId(null)}
      />
      {editor && (
        <JobEditor
          {...editor}
          handlers={handlers}
          events={events}
          onClose={() => setEditor(null)}
          onSaved={(id) => {
            setEditor(null)
            if (id) {
              setPage(0)
              setSelectedJobId(id)
            }
            void refresh()
          }}
        />
      )}
    </div>
  )
}
