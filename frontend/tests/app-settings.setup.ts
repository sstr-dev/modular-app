import { mkdirSync, writeFileSync } from "node:fs"
import path from "node:path"
import { expect, test as setup } from "@playwright/test"
import {
  apiUrl,
  logout,
  RESTORE_FILE,
  superuserHeaders,
} from "./utils/appSettings"

// Sign-up flows (sign-up, reset-password) need self-registration. Turn it on
// for the run if it is off and remember that, so the teardown restores the
// instance's setting (runs may target a development instance).
setup("enable self-registration for the run", async ({ request }) => {
  const headers = await superuserHeaders(request)
  try {
    const current = await request.get(`${apiUrl}/api/v1/app-settings`, {
      headers,
    })
    expect(current.ok(), await current.text()).toBeTruthy()
    const settings = await current.json()
    const restore = settings.registration_enabled ? null : settings
    if (restore) {
      const updated = await request.put(`${apiUrl}/api/v1/app-settings`, {
        headers,
        data: { ...settings, registration_enabled: true },
      })
      expect(updated.ok(), await updated.text()).toBeTruthy()
    }
    mkdirSync(path.dirname(RESTORE_FILE), { recursive: true })
    writeFileSync(RESTORE_FILE, JSON.stringify({ settings: restore }))
  } finally {
    await logout(request, headers)
  }
})
