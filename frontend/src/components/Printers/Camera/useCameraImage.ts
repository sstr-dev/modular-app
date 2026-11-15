import { useEffect, useRef, useState } from "react"

const base = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "")
const cameraUrl = (
  printerId: string,
  cameraId: string,
  kind: "snapshot" | "stream",
) => `${base}/api/v1/printer-cameras/${printerId}/${cameraId}/${kind}`

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem("access_token")
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function failure(response: Response): Promise<string> {
  try {
    const body = await response.json()
    if (typeof body?.detail === "string") return body.detail
  } catch {
    // not JSON
  }
  return `Camera unavailable (HTTP ${response.status})`
}

const HEADER_END = new Uint8Array([13, 10, 13, 10])

function indexOf(buffer: Uint8Array, pattern: Uint8Array, from = 0): number {
  outer: for (let i = from; i <= buffer.length - pattern.length; i++) {
    for (let j = 0; j < pattern.length; j++)
      if (buffer[i + j] !== pattern[j]) continue outer
    return i
  }
  return -1
}

/**
 * Frames of the backend's MJPEG stream (parts with Content-Length). Images
 * are fetched with the access token, so they cannot be plain <img> URLs.
 */
export async function readStream(
  body: ReadableStream<Uint8Array>,
  onFrame: (frame: Blob) => void,
): Promise<void> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = new Uint8Array(0)
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return
    const merged = new Uint8Array(buffer.length + value.length)
    merged.set(buffer)
    merged.set(value, buffer.length)
    buffer = merged
    for (;;) {
      const end = indexOf(buffer, HEADER_END)
      if (end < 0) break
      const headers = decoder.decode(buffer.subarray(0, end))
      const length = Number(/content-length:\s*(\d+)/i.exec(headers)?.[1])
      const type = /content-type:\s*([^\r\n]+)/i.exec(headers)?.[1]
      if (!length) throw new Error("Unexpected camera stream")
      const start = end + HEADER_END.length
      if (buffer.length < start + length) break
      onFrame(
        new Blob([buffer.slice(start, start + length)], {
          type: type ?? "image/jpeg",
        }),
      )
      buffer = buffer.slice(start + length)
    }
  }
}

export type CameraMode = "live" | "snapshot" | "off"

/**
 * Object URL of the printer's current camera image: a live MJPEG stream, or
 * a snapshot refreshed every `refreshMs` (skipped while the tab is hidden).
 */
export function useCameraImage(
  printerId: string,
  cameraId: string,
  mode: CameraMode,
  refreshMs = 15_000,
) {
  const [src, setSrc] = useState<string>()
  const [error, setError] = useState<string>()
  const [attempt, setAttempt] = useState(0)
  const current = useRef<string>(undefined)

  // biome-ignore lint/correctness/useExhaustiveDependencies: `attempt` restarts the request (Retry)
  useEffect(() => {
    if (mode === "off") return
    const abort = new AbortController()
    const show = (frame: Blob) => {
      const next = URL.createObjectURL(frame)
      if (current.current) URL.revokeObjectURL(current.current)
      current.current = next
      setSrc(next)
      setError(undefined)
    }
    const fail = (reason: unknown) => {
      if (abort.signal.aborted) return
      setError(reason instanceof Error ? reason.message : String(reason))
    }
    let timer: ReturnType<typeof setInterval> | undefined
    if (mode === "live") {
      void (async () => {
        try {
          const response = await fetch(
            cameraUrl(printerId, cameraId, "stream"),
            {
              headers: authHeaders(),
              signal: abort.signal,
            },
          )
          if (!response.ok || !response.body)
            throw new Error(await failure(response))
          await readStream(response.body, show)
          throw new Error("The camera stream ended")
        } catch (reason) {
          fail(reason)
        }
      })()
    } else {
      const load = async () => {
        if (document.hidden) return
        try {
          const response = await fetch(
            cameraUrl(printerId, cameraId, "snapshot"),
            {
              headers: authHeaders(),
              signal: abort.signal,
            },
          )
          if (!response.ok) throw new Error(await failure(response))
          show(await response.blob())
        } catch (reason) {
          fail(reason)
        }
      }
      void load()
      timer = setInterval(() => void load(), refreshMs)
    }
    return () => {
      abort.abort()
      clearInterval(timer)
    }
  }, [printerId, cameraId, mode, refreshMs, attempt])

  useEffect(
    () => () => {
      if (current.current) URL.revokeObjectURL(current.current)
    },
    [],
  )

  return {
    src,
    error,
    retry: () => {
      setError(undefined)
      setAttempt((value) => value + 1)
    },
  }
}
