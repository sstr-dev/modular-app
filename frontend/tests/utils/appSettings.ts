import { type APIRequestContext, expect } from "@playwright/test"
import { firstSuperuser, firstSuperuserPassword } from "../config.ts"

/** Backend base URL the tests talk to (as the frontend does). */
export const apiUrl = (
  process.env.VITE_API_URL ?? "http://localhost:8000"
).replace(/\/$/, "")

/** File where the setup remembers settings to restore after the run. */
export const RESTORE_FILE = "playwright/.auth/app-settings-restore.json"

/** Bearer headers of the first superuser (a fresh session). */
export async function superuserHeaders(
  request: APIRequestContext,
): Promise<Record<string, string>> {
  const response = await request.post(`${apiUrl}/api/v1/login/access-token`, {
    form: { username: firstSuperuser, password: firstSuperuserPassword },
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  const { access_token } = await response.json()
  return { Authorization: `Bearer ${access_token}` }
}

/** Ends the session opened by `superuserHeaders`. */
export async function logout(
  request: APIRequestContext,
  headers: Record<string, string>,
) {
  await request.post(`${apiUrl}/api/v1/login/logout`, { headers })
}
