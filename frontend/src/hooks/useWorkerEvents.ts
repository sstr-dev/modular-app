import { useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"

/** Authenticated SSE invalidations; snapshots and polling recover missed events. */
export default function useWorkerEvents(
  path: string | undefined,
  enabled: boolean,
) {
  const client = useQueryClient()
  const [status, setStatus] = useState<
    "connecting" | "live" | "reconnecting" | "unauthorized"
  >("connecting")

  useEffect(() => {
    if (!enabled || !path) return
    let stopped = false
    let controller: AbortController | undefined
    let reconnect: ReturnType<typeof setTimeout> | undefined
    let refresh: ReturnType<typeof setTimeout> | undefined
    let watchdog: ReturnType<typeof setTimeout> | undefined
    let delay = 1000
    const pending = new Set<string>()
    const invalidate = (topic: string) => {
      pending.add("workers")
      if (topic !== "worker.changed") {
        for (const key of ["worker_tasks", "apps", "app_jobs"]) pending.add(key)
      }
      if (refresh) return
      refresh = setTimeout(() => {
        refresh = undefined
        for (const key of pending)
          void client.invalidateQueries({ queryKey: [key] })
        pending.clear()
      }, 250)
    }
    const connect = async () => {
      controller = new AbortController()
      const token = localStorage.getItem("access_token")
      const resetWatchdog = () => {
        clearTimeout(watchdog)
        watchdog = setTimeout(() => controller?.abort(), 25000)
      }
      try {
        resetWatchdog()
        const response = await fetch(
          `${(import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "")}${path}`,
          {
            headers: {
              Accept: "text/event-stream",
              ...(token ? { Authorization: `Bearer ${token}` } : {}),
            },
            signal: controller.signal,
            cache: "no-store",
          },
        )
        if (
          response.status === 401 ||
          response.status === 403 ||
          response.status === 400
        ) {
          setStatus("unauthorized")
          void client.invalidateQueries({ queryKey: ["currentUser"] })
          return
        }
        if (
          !response.ok ||
          !response.body ||
          !response.headers.get("content-type")?.includes("text/event-stream")
        )
          throw new Error("Live stream unavailable")
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ""
        try {
          while (!stopped) {
            const { done, value } = await reader.read()
            if (done) break
            resetWatchdog()
            buffer += decoder.decode(value, { stream: true })
            if (buffer.length > 65536) throw new Error("Invalid live event")
            let boundary = buffer.indexOf("\n\n")
            while (boundary !== -1) {
              const frame = buffer.slice(0, boundary)
              buffer = buffer.slice(boundary + 2)
              const event = frame
                .split("\n")
                .find((line) => line.startsWith("event: "))
                ?.slice(7)
              const topic = frame
                .split("\n")
                .find((line) => line.startsWith("data: "))
                ?.slice(6)
              if (event === "unavailable")
                throw new Error("Live stream unavailable")
              if (event === "ready") {
                setStatus("live")
                delay = 1000
                invalidate("ready")
              } else if (event === "change" && topic) invalidate(topic)
              boundary = buffer.indexOf("\n\n")
            }
          }
        } finally {
          await reader.cancel().catch(() => undefined)
          reader.releaseLock()
        }
      } catch {
        // Polling stays active while Pub/Sub or the network is unavailable.
      } finally {
        clearTimeout(watchdog)
        controller.abort()
      }
      if (!stopped) {
        setStatus("reconnecting")
        reconnect = setTimeout(() => {
          void connect()
        }, delay)
        delay = Math.min(delay * 2, 15000)
      }
    }
    setStatus("connecting")
    void connect()
    return () => {
      stopped = true
      controller?.abort()
      clearTimeout(reconnect)
      clearTimeout(refresh)
      clearTimeout(watchdog)
    }
  }, [client, enabled, path])
  return status
}
