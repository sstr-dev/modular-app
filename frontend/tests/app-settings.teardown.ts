import { existsSync, readFileSync, rmSync } from "node:fs"
import { expect, test as teardown } from "@playwright/test"
import {
  apiUrl,
  logout,
  RESTORE_FILE,
  superuserHeaders,
} from "./utils/appSettings"

teardown("restore app settings changed for the run", async ({ request }) => {
  if (!existsSync(RESTORE_FILE)) return
  const { settings } = JSON.parse(readFileSync(RESTORE_FILE, "utf-8"))
  if (settings) {
    const headers = await superuserHeaders(request)
    try {
      const restored = await request.put(`${apiUrl}/api/v1/app-settings`, {
        headers,
        data: settings,
      })
      expect(restored.ok(), await restored.text()).toBeTruthy()
    } finally {
      await logout(request, headers)
    }
  }
  rmSync(RESTORE_FILE)
})
