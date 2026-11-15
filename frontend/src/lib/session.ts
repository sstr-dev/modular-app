import { AxiosError } from "axios"
import { LoginService } from "@/client"

const TOKEN = "access_token"
// Backend answers for a token whose session ended (expired, revoked, logged
// out elsewhere) or that cannot be read; other 403s are missing permissions.
const ENDED = new Set([
  "Session expired or revoked",
  "Could not validate credentials",
])

/** The request failed because the session ended: sign in again. */
export function sessionEnded(error: unknown): boolean {
  if (!(error instanceof AxiosError)) return false
  const status = error.response?.status
  const detail = (error.response?.data as { detail?: unknown } | undefined)
    ?.detail
  return status === 401 || (status === 403 && ENDED.has(String(detail)))
}

/**
 * Sliding session: exchanges the token for a fresh one of the same session
 * (the backend does so once the token is an hour old; else it returns it).
 */
export async function refreshSession(): Promise<void> {
  const token = localStorage.getItem(TOKEN)
  if (!token) return
  const { data } = await LoginService.refreshSession()
  // Not replaced meanwhile (logout, another tab's refresh).
  if (data.access_token !== token && localStorage.getItem(TOKEN) === token)
    localStorage.setItem(TOKEN, data.access_token)
}
