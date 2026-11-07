import { useMutation } from "@tanstack/react-query"
import { useBlocker } from "@tanstack/react-router"
import { useState } from "react"
import { JobsService, type RulePublic, type SchedulePublic } from "@/client"
import { JsonEditor, parseJson } from "@/components/Common/JsonEditor"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

export function JobEditor({
  mode,
  rule,
  schedule,
  handlers,
  events,
  onClose,
  onSaved,
}: {
  mode: "job" | "rule" | "schedule"
  rule?: RulePublic
  schedule?: SchedulePublic
  handlers: string[]
  events: string[]
  onClose: () => void
  onSaved: (jobId?: string) => void
}) {
  const initial = schedule ?? rule
  const initialConfig = (schedule?.payload?.config ??
    rule?.config ??
    {}) as Record<string, unknown>
  const localDate = (seconds: number) => {
    const date = new Date(seconds * 1000)
    return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
      .toISOString()
      .slice(0, 16)
  }
  const [interval, setInterval] = useState(schedule?.interval_seconds ?? 86400)
  const [nextRun, setNextRun] = useState(
    localDate(schedule?.next_run_at ?? Date.now() / 1000 + 3600),
  )
  const [successDays, setSuccessDays] = useState(
    Number(initialConfig.succeeded_days ?? 30),
  )
  const [failedDays, setFailedDays] = useState(
    Number(initialConfig.failed_days ?? 90),
  )
  const [batchSize, setBatchSize] = useState(
    Number(initialConfig.batch_size ?? 1000),
  )
  const [name, setName] = useState(initial?.name ?? "")
  const [event, setEvent] = useState(rule?.event ?? events[0] ?? "")
  const [handler, setHandler] = useState(
    initial?.handler ??
      (mode === "schedule" && handlers.includes("maintenance.cleanup")
        ? "maintenance.cleanup"
        : undefined) ??
      (handlers.includes("webhook") ? "webhook" : (handlers[0] ?? "")),
  )
  const [url, setUrl] = useState(String(initialConfig.url ?? ""))
  const [config, setConfig] = useState(JSON.stringify(initialConfig, null, 2))
  const [conditions, setConditions] = useState(
    JSON.stringify(rule?.conditions ?? {}, null, 2),
  )
  const [data, setData] = useState(
    JSON.stringify(schedule?.payload?.data ?? {}, null, 2),
  )
  const [attempts, setAttempts] = useState(initial?.max_attempts ?? 3)
  const [enabled, setEnabled] = useState(initial?.enabled ?? true)
  const [dirty, setDirty] = useState(false)
  const [error, setError] = useState("")
  const { showSuccessToast, showErrorToast } = useCustomToast()
  useBlocker({
    shouldBlockFn: () => dirty && !window.confirm("Discard unsaved changes?"),
    enableBeforeUnload: () => dirty,
  })
  const buildConfiguration = () => {
    if (handler === "webhook") return { url }
    if (handler === "maintenance.cleanup") {
      return {
        succeeded_days: successDays,
        failed_days: failedDays,
        batch_size: batchSize,
      }
    }
    return parseJson(config, true)
  }
  type Configuration = ReturnType<typeof buildConfiguration>

  const saveSchedule = async (configuration: Configuration) => {
    const body = {
      name,
      handler,
      enabled,
      interval_seconds: interval,
      next_run_at: new Date(nextRun).getTime() / 1000,
      max_attempts: attempts,
      payload: { config: configuration, data: parseJson(data, true) },
    }
    if (!Number.isFinite(body.next_run_at))
      throw new Error("Choose a valid first run time.")
    if (schedule)
      await JobsService.updateSchedule({
        path: { schedule_id: schedule.id },
        body: { ...body, revision: schedule.revision },
      })
    else await JobsService.createSchedule({ body })
    return undefined
  }

  const createJob = async (configuration: Configuration) => {
    const body = {
      handler,
      max_attempts: attempts,
      payload: { config: configuration, data: parseJson(data, true) },
    }
    if (new TextEncoder().encode(JSON.stringify(body.payload)).length > 65536)
      throw new Error("Payload must not exceed 64 KiB.")
    const result = await JobsService.createJob({ body })
    if (result.data.error) showErrorToast(result.data.error)
    return result.data.id
  }

  const saveRule = async (configuration: Configuration) => {
    const body = {
      name,
      event,
      handler,
      enabled,
      max_attempts: attempts,
      config: configuration,
      conditions: parseJson(conditions, true),
    }
    if (rule) await JobsService.updateRule({ path: { rule_id: rule.id }, body })
    else await JobsService.createRule({ body })
    return undefined
  }

  const save = useMutation({
    mutationFn: async () => {
      const configuration = buildConfiguration()
      if (handler === "webhook") {
        const target = new URL(url)
        if (
          target.protocol !== "https:" ||
          target.username ||
          target.password ||
          target.hash
        )
          throw new Error("Use an HTTPS URL without credentials or fragment.")
      }
      switch (mode) {
        case "schedule":
          return saveSchedule(configuration)
        case "job":
          return createJob(configuration)
        case "rule":
          return saveRule(configuration)
      }
    },
    onSuccess: (id) => {
      setDirty(false)
      showSuccessToast(
        mode === "job"
          ? "Job created"
          : mode === "schedule"
            ? "Schedule saved"
            : "Rule saved",
      )
      onSaved(id)
    },
    onError: (error: Error) => {
      handleError.call(setError, error)
    },
  })
  const close = () => {
    if (
      !save.isPending &&
      (!dirty || window.confirm("Discard unsaved changes?"))
    )
      onClose()
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close()
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {mode === "schedule"
              ? schedule
                ? "Edit schedule"
                : "New schedule"
              : mode === "job"
                ? "New job"
                : rule
                  ? "Edit event rule"
                  : "New event rule"}
          </DialogTitle>
          <DialogDescription>
            {mode === "job"
              ? "Create a background job and follow its progress."
              : mode === "schedule"
                ? "Run a background job repeatedly at a fixed interval."
                : "Trigger a background job when an event matches your conditions."}
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onChange={() => setDirty(true)}
          onSubmit={(e) => {
            e.preventDefault()
            setError("")
            save.mutate()
          }}
        >
          <fieldset disabled={save.isPending} className="space-y-4">
            {mode !== "job" && (
              <>
                <Label htmlFor="rule-name">Name</Label>
                <Input
                  id="rule-name"
                  value={name}
                  required
                  maxLength={200}
                  onChange={(e) => setName(e.target.value)}
                />
              </>
            )}
            {mode === "rule" && (
              <>
                <Label htmlFor="rule-event">Event</Label>
                <select
                  id="rule-event"
                  className="w-full rounded-md border bg-background p-2"
                  value={event}
                  required
                  onChange={(e) => setEvent(e.target.value)}
                >
                  {[...new Set([...events, ...(rule ? [rule.event] : [])])].map(
                    (item) => (
                      <option key={item}>{item}</option>
                    ),
                  )}
                </select>
              </>
            )}
            {mode === "schedule" && (
              <>
                <Label htmlFor="schedule-interval">Interval (seconds)</Label>
                <Input
                  id="schedule-interval"
                  type="number"
                  min={60}
                  max={31536000}
                  required
                  value={interval}
                  onChange={(e) => setInterval(Number(e.target.value))}
                />
                <p className="text-sm text-muted-foreground">
                  86400 seconds = daily. Missed intervals produce one run;
                  active jobs never overlap.
                </p>
                <Label htmlFor="schedule-next">Next run (local time)</Label>
                <Input
                  id="schedule-next"
                  type="datetime-local"
                  required
                  value={nextRun}
                  onChange={(e) => setNextRun(e.target.value)}
                />
                <Label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={enabled}
                    onChange={(e) => setEnabled(e.target.checked)}
                  />
                  Enabled
                </Label>
              </>
            )}
            <Label htmlFor="job-handler">Handler</Label>
            <select
              id="job-handler"
              className="w-full rounded-md border bg-background p-2"
              value={handler}
              required
              onChange={(e) => setHandler(e.target.value)}
            >
              {[
                ...new Set([
                  ...handlers,
                  ...(initial ? [initial.handler] : []),
                ]),
              ].map((item) => (
                <option key={item}>{item}</option>
              ))}
            </select>
            {handler === "webhook" ? (
              <>
                <Label htmlFor="webhook-url">Webhook URL</Label>
                <Input
                  id="webhook-url"
                  type="url"
                  value={url}
                  required
                  placeholder="https://example.com/webhook"
                  onChange={(e) => setUrl(e.target.value)}
                />
              </>
            ) : handler === "maintenance.cleanup" ? (
              <>
                <p className="text-sm text-muted-foreground">
                  Deletes expired completed jobs only. Pending and running jobs
                  are retained.
                </p>
                <Label htmlFor="cleanup-success">
                  Keep successful jobs (days)
                </Label>
                <Input
                  id="cleanup-success"
                  type="number"
                  min={1}
                  max={3650}
                  required
                  value={successDays}
                  onChange={(e) => setSuccessDays(Number(e.target.value))}
                />
                <Label htmlFor="cleanup-failed">Keep failed jobs (days)</Label>
                <Input
                  id="cleanup-failed"
                  type="number"
                  min={1}
                  max={3650}
                  required
                  value={failedDays}
                  onChange={(e) => setFailedDays(Number(e.target.value))}
                />
                <Label htmlFor="cleanup-batch">Maximum deletions per run</Label>
                <Input
                  id="cleanup-batch"
                  type="number"
                  min={1}
                  max={10000}
                  required
                  value={batchSize}
                  onChange={(e) => setBatchSize(Number(e.target.value))}
                />
              </>
            ) : (
              <JsonEditor
                id="job-config"
                label="Configuration"
                value={config}
                onChange={(e) => setConfig(e.target.value)}
              />
            )}
            {mode === "rule" ? (
              <>
                <JsonEditor
                  id="rule-conditions"
                  label="Conditions"
                  help="Exact matches on event data fields. All conditions must match; {} matches every occurrence."
                  value={conditions}
                  onChange={(e) => setConditions(e.target.value)}
                />
                <Label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={enabled}
                    onChange={(e) => setEnabled(e.target.checked)}
                  />
                  Enabled
                </Label>
              </>
            ) : handler === "maintenance.cleanup" ? null : (
              <JsonEditor
                id="job-data"
                label="Data"
                help="JSON object sent to the handler."
                value={data}
                onChange={(e) => setData(e.target.value)}
              />
            )}
            <Label htmlFor="job-attempts">Maximum attempts</Label>
            <Input
              id="job-attempts"
              type="number"
              min={1}
              max={10}
              required
              value={attempts}
              onChange={(e) => setAttempts(Number(e.target.value))}
            />
            {error && (
              <p role="alert" className="text-destructive">
                {error}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={close}>
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={!handler || (mode === "rule" && !event)}
              >
                {save.isPending
                  ? "Saving…"
                  : mode === "job"
                    ? "Create job"
                    : mode === "schedule"
                      ? "Save schedule"
                      : "Save rule"}
              </Button>
            </div>
          </fieldset>
        </form>
      </DialogContent>
    </Dialog>
  )
}
