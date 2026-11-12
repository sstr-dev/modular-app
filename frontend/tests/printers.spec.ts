import { expect, type Page, test } from "@playwright/test"

test.use({ storageState: { cookies: [], origins: [] } })

async function mockPrinters(
  page: Page,
  superuser = true,
  settings?: Record<string, unknown>,
) {
  const printer = {
    provider_settings: settings,
    id: "p1",
    version: 1,
    name: "Workshop",
    provider: "moonraker",
    provider_variant: null,
    model: null,
    group: "Lab",
    notes: "",
    detected_name: null,
    detected_model: null,
    detected_version: "v1.0",
    detected_at: null,
    created_at: null,
    updated_at: null,
  }
  let rows = [printer]
  const writes: Record<string, unknown>[] = []
  let conflict = false
  let reads = 0
  await page.addInitScript(() => localStorage.setItem("access_token", "test"))
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.pathname.endsWith("/users/me"))
      return route.fulfill({
        json: {
          id: "user",
          email: "admin@example.com",
          is_active: true,
          is_superuser: superuser,
          permissions: [],
        },
      })
    if (url.pathname.endsWith("/printer-dashboard/groups"))
      return route.fulfill({
        json: [
          { name: "Lab", printers: 1, active: 1 },
          { name: "Shop", printers: 0, active: 0 },
        ],
      })
    if (!url.pathname.includes("/printers"))
      return route.fulfill({ json: { data: [], count: 0 } })
    if (request.method() === "GET") {
      reads++
      if (!url.pathname.endsWith("/printers/"))
        return route.fulfill({ json: rows[0] })
      const matches = rows.filter(
        (row) =>
          !url.searchParams.get("group") ||
          row.group === url.searchParams.get("group"),
      )
      return route.fulfill({ json: { data: matches, count: matches.length } })
    }
    if (request.method() === "DELETE") {
      rows = []
      return route.fulfill({ json: { message: "Deleted" } })
    }
    const body = request.postDataJSON()
    writes.push(body)
    if (conflict)
      return route.fulfill({
        status: 409,
        json: { detail: "Version conflict" },
      })
    const { provider_parms: _parameters, ...fields } = body
    rows = [
      {
        ...printer,
        ...fields,
        version: request.method() === "POST" ? 1 : body.version + 1,
      },
    ]
    return route.fulfill({ json: rows[0] })
  })
  return {
    writes,
    reads: () => reads,
    conflict: (value: boolean) => {
      conflict = value
      if (value) rows[0].version = 2
    },
  }
}

test("create edit filter and delete", async ({ page }) => {
  const api = await mockPrinters(page)
  await page.goto("/printers")
  await page.getByRole("button", { name: "New printer" }).click()
  await page.getByLabel("Name", { exact: true }).fill("New machine")
  await page.getByLabel("Group", { exact: true }).fill("Lab")
  await page.getByLabel("Use advanced JSON", { exact: true }).check()
  await page.getByLabel("Connection parameters (JSON)").fill("[]")
  await page.getByRole("button", { name: "Save printer" }).click()
  await expect(page.getByRole("alert")).toContainText("JSON object")
  expect(api.writes).toHaveLength(0)
  await page
    .getByLabel("Connection parameters (JSON)")
    .fill('{"api_key":"secret"}')
  await page.getByRole("button", { name: "Save printer" }).click()
  await expect(
    page.getByRole("cell", { name: "New machine", exact: true }),
  ).toBeVisible()
  expect(api.writes[0].provider_parms).toEqual({ api_key: "secret" })
  await page.getByRole("button", { name: "Details / Edit" }).click()
  await expect(
    page.getByLabel("Edit connection settings", { exact: true }),
  ).not.toBeChecked()
  await expect(page.getByLabel("Connection parameters (JSON)")).toHaveCount(0)
  await expect(page.getByText("v1.0", { exact: true })).toBeVisible()
  await page.getByLabel("Name", { exact: true }).fill("Renamed")
  await page.getByRole("button", { name: "Save printer" }).click()
  await expect(
    page.getByRole("cell", { name: "Renamed", exact: true }),
  ).toBeVisible()
  expect(api.writes[1]).toMatchObject({ version: 1, name: "Renamed" })
  expect(api.writes[1]).not.toHaveProperty("provider_parms")
  expect(api.writes[1]).not.toHaveProperty("detected_version")
  // Searchable group filter: type to narrow the list, then pick a group.
  await page.getByRole("combobox", { name: "Filter by group" }).click()
  await page.getByPlaceholder("Search groups…").fill("sho")
  await expect(page.getByRole("option")).toHaveText([
    "Shop0 active / 0 printers",
  ])
  await page.getByRole("option", { name: /Shop/ }).click()
  await expect(page.getByText("No printers found.")).toBeVisible()
  await page.getByRole("combobox", { name: "Filter by group" }).click()
  await page.getByRole("option", { name: /^Lab/ }).click()
  await expect(
    page.getByRole("combobox", { name: "Filter by group" }),
  ).toHaveText("Lab")
  await page.getByRole("button", { name: "Delete", exact: true }).click()
  await page.getByRole("button", { name: "Cancel", exact: true }).click()
  await expect(
    page.getByRole("cell", { name: "Renamed", exact: true }),
  ).toBeVisible()
  await page.getByRole("button", { name: "Delete", exact: true }).click()
  await page
    .getByRole("button", { name: "Delete printer", exact: true })
    .click()
  await expect(page.getByText("No printers found.")).toBeVisible()
})

test("conflict preserves draft until confirmed reload", async ({ page }) => {
  const api = await mockPrinters(page)
  await page.goto("/printers")
  await page.getByRole("button", { name: "Details / Edit" }).click()
  await page.getByLabel("Name", { exact: true }).fill("My draft")
  api.conflict(true)
  await page.getByRole("button", { name: "Save printer" }).click()
  await expect(page.getByRole("alert")).toContainText(
    "Your edits are preserved",
  )
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("My draft")
  await expect(
    page.getByRole("button", { name: "Save printer" }),
  ).toBeDisabled()
  await page.getByRole("button", { name: "Reload latest" }).click()
  await page.getByRole("button", { name: "Discard and reload" }).click()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Workshop")
  api.conflict(false)
  await page.getByRole("button", { name: "Save printer" }).click()
  await expect(
    page.getByRole("heading", { name: "Edit printer" }),
  ).not.toBeVisible()
  expect(api.writes[1].version).toBe(2)
})

test("normal user is redirected without accessing inventory", async ({
  page,
}) => {
  const api = await mockPrinters(page, false)
  await page.goto("/printers")
  await expect(page).toHaveURL(/\/$/)
  await expect(
    page.getByRole("link", { name: "Printers", exact: true }),
  ).toHaveCount(0)
  expect(api.reads()).toBe(0)
})

test("connection form sends each Moonraker variant without exposing saved keys", async ({
  page,
}) => {
  const api = await mockPrinters(page)
  await page.goto("/printers")
  for (const [label, value] of [
    ["Default", "default"],
    ["Creality", "creality"],
    ["Creality NexusP", "creality_nexusp"],
  ]) {
    await page.getByRole("button", { name: "New printer" }).click()
    await page.getByLabel("Name", { exact: true }).fill(label)
    await page.getByLabel("Provider variant", { exact: true }).click()
    await page.getByRole("option", { name: label, exact: true }).click()
    await page
      .getByLabel("Moonraker URL", { exact: true })
      .fill("http://printer:7125")
    await page.getByLabel("API key", { exact: true }).fill("secret-key")
    await page.getByRole("button", { name: "Save printer" }).click()
    await expect(
      page.getByRole("heading", { name: "New printer", exact: true }),
    ).not.toBeVisible()
    expect(api.writes.at(-1)).toMatchObject({
      provider_variant: value,
      provider_parms: { url: "http://printer:7125", api_key: "secret-key" },
    })
  }
})

test("WebSocket capture and logging settings are saved separately", async ({
  page,
}) => {
  const api = await mockPrinters(page)
  await page.goto("/printers")
  await page.getByRole("button", { name: "New printer" }).click()
  await page.getByLabel("Name", { exact: true }).fill("Live printer")
  await page
    .getByLabel("Moonraker URL", { exact: true })
    .fill("http://printer:7125")
  await page
    .getByLabel("WebSocket URL (optional)")
    .fill("ws://printer:7125/websocket")
  await page
    .getByLabel("Capture events", { exact: true })
    .fill("notify_status_update, notify_filelist_changed")
  await page.getByLabel("Log sent messages", { exact: true }).check()
  await page.getByLabel("Log received messages", { exact: true }).check()
  await page
    .getByLabel("Log events / methods", { exact: true })
    .fill("notify_gcode_response, printer.objects.subscribe")
  await page
    .getByLabel("Object subscriptions (JSON, optional)")
    .fill('{"extruder":["temperature"],"box":null}')
  await page.getByRole("button", { name: "Save printer" }).click()
  await expect(
    page.getByRole("heading", { name: "New printer", exact: true }),
  ).not.toBeVisible()
  expect(api.writes[0].provider_parms).toMatchObject({
    websocket: {
      enabled: true,
      url: "ws://printer:7125/websocket",
      capture_events: ["notify_status_update", "notify_filelist_changed"],
      objects: { extruder: ["temperature"], box: null },
      logging: {
        send: true,
        receive: true,
        payload: false,
        events: ["notify_gcode_response", "printer.objects.subscribe"],
      },
    },
  })
})

test("prefills connection settings and preserves an unchanged key", async ({
  page,
}) => {
  const api = await mockPrinters(page, true, {
    url: "http://existing:7125",
    websocket: {
      enabled: true,
      logging: { receive: true, events: ["notify_klippy_ready"] },
    },
  })
  await page.goto("/printers")
  await page.getByRole("button", { name: "Details / Edit" }).click()
  await expect(page.getByLabel("Moonraker URL", { exact: true })).toHaveValue(
    "http://existing:7125",
  )
  await expect(page.getByLabel("API key", { exact: true })).toHaveValue("")
  await expect(
    page.getByLabel("Log received messages", { exact: true }),
  ).toBeChecked()
  await page.getByLabel("Log received messages", { exact: true }).uncheck()
  await page.getByRole("button", { name: "Save printer" }).click()
  await expect.poll(() => api.writes.length).toBe(1)
  expect(api.writes[0].merge_provider_parms).toBe(true)
  expect(api.writes[0].provider_parms).not.toHaveProperty("api_key")
})
