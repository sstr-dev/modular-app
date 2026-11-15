import { expect, test } from "@playwright/test"
import { mockApiFallback, mockPrinter, mockUser } from "./utils/apiMocks"

test.use({ storageState: { cookies: [], origins: [] } })

test("user opens printer overview and details without management access", async ({
  page,
}) => {
  const printer = mockPrinter({
    id: "printer",
    name: "Workshop",
    group: "Lab",
    model: "K1C",
    detected_model: null,
    detected_name: "klipper",
    detected_version: "v1.2.3",
    connection: "online",
    state: "printing",
    observed_at: new Date().toISOString(),
    filename: "part.gcode",
    progress: 0.42,
    print_duration: 3660,
    temperatures: [{ name: "extruder", current: 200, target: 210 }],
  })
  let historyRequests = 0
  let sendHistory: (() => void) | undefined
  let sendUpdate: ((message: string) => void) | undefined
  await page.routeWebSocket("**/api/v1/rpc/ws", (ws) => {
    sendUpdate = (message) =>
      ws.send(
        JSON.stringify({
          jsonrpc: "2.0",
          method: "printers.changed",
          params: { subscription: "test-sub", ...JSON.parse(message) },
        }),
      )
    ws.onMessage((raw) => {
      const request = JSON.parse(String(raw))
      if (request.method === "auth.login") {
        expect(request.params).toEqual({ token: "test" })
        ws.send(
          JSON.stringify({
            jsonrpc: "2.0",
            id: request.id,
            result: { version: 1 },
          }),
        )
      } else if (request.method === "printers.subscribe") {
        ws.send(
          JSON.stringify({
            jsonrpc: "2.0",
            id: request.id,
            result: { subscription: "test-sub" },
          }),
        )
        sendUpdate?.(
          JSON.stringify({
            type: "snapshot",
            count: 1,
            live_available: true,
            data: [printer],
          }),
        )
      } else if (request.method === "printers.history") {
        historyRequests++
        expect(request.params).toEqual({
          printer_id: "printer",
          skip: 0,
          limit: 20,
        })
        sendHistory = () =>
          ws.send(
            JSON.stringify({
              jsonrpc: "2.0",
              id: request.id,
              result: {
                skip: 0,
                limit: 20,
                has_more: false,
                data: [
                  {
                    id: "job-1",
                    filename: "history.gcode",
                    state: "completed",
                    started_at: "2026-10-31T10:00:00+00:00",
                    finished_at: null,
                    print_duration: 120,
                    total_duration: 180,
                    filament_used_mm: 1000,
                  },
                ],
              },
            }),
          )
      } else {
        ws.send(JSON.stringify({ jsonrpc: "2.0", id: request.id, result: {} }))
      }
    })
  })
  await page.addInitScript(() => localStorage.setItem("access_token", "test"))
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith("/users/me"))
      return route.fulfill({
        json: mockUser({
          id: "user",
          email: "reader@example.com",
          is_active: true,
          is_superuser: false,
          permissions: ["printers:read", "printers:details"],
        }),
      })
    if (path.endsWith("/printer-dashboard/printer/jobs"))
      return route.fulfill({ json: { data: [], count: 0 } })
    if (path.endsWith("/printer-dashboard/"))
      return route.fulfill({
        json: {
          count: 1,
          live_available: true,
          data: [printer],
        },
      })
    if (path.endsWith("/printer-dashboard/groups"))
      return route.fulfill({ json: [] })
    return mockApiFallback(route)
  })
  await page.goto("/printer-dashboard")
  await expect(page.getByLabel("View Workshop", { exact: true })).toBeVisible()
  await expect(page.getByText("Printing", { exact: true })).toBeVisible()
  await expect(page.getByText("42%", { exact: true })).toBeVisible()
  await expect(
    page.getByRole("link", { name: "Printer management", exact: true }),
  ).toHaveCount(0)
  await page.getByLabel("View Workshop", { exact: true }).click()
  await expect(page).toHaveURL("/printer-dashboard/printer")
  const details = page.getByRole("tabpanel")
  expect(historyRequests).toBe(0)
  await page.getByRole("tab", { name: "Job history", exact: true }).click()
  await expect(details.getByText("No prints recorded yet.")).toBeVisible()
  expect(historyRequests).toBe(0)
  await page.getByText("Load history from the printer", { exact: true }).click()
  await expect(details.getByText("Loading job history…")).toBeVisible()
  await expect.poll(() => historyRequests).toBe(1)
  sendHistory?.()
  await expect(
    details.getByText("history.gcode", { exact: true }),
  ).toBeVisible()
  await expect(details.getByText("1.00 m", { exact: true })).toBeVisible()
  await page.getByRole("tab", { name: "Printer info", exact: true }).click()
  await expect(details.getByText("v1.2.3", { exact: true })).toBeVisible()
  await page.getByRole("tab", { name: "Material", exact: true }).click()
  await expect(details.getByText("Active tool", { exact: true })).toBeVisible()
  await page.getByRole("tab", { name: "Status", exact: true }).click()
  await expect(details.getByText("1h 1m", { exact: true })).toBeVisible()
  await expect(details.getByText("part.gcode", { exact: true })).toBeVisible()
  await expect(
    details.getByRole("button", { name: "Save printer" }),
  ).toHaveCount(0)
  await expect(page.getByText("Live", { exact: true })).toBeVisible()
  sendUpdate?.(
    JSON.stringify({
      type: "update",
      data: [{ ...printer, state: "paused", progress: 0.5 }],
      removed: [],
      order: [printer.id],
      count: 1,
      live_available: true,
    }),
  )
  await expect(details.getByText("Paused", { exact: true })).toBeVisible()
  await expect(details.getByText("50%", { exact: true })).toBeVisible()
  sendUpdate?.(
    JSON.stringify({
      type: "update",
      data: [],
      removed: [printer.id],
      order: [],
      count: 0,
      live_available: true,
    }),
  )
  await expect(page.getByText("This printer no longer exists.")).toBeVisible()
})

for (const permissions of [[], ["printers:read"]]) {
  test(`printer access with ${permissions.join(",") || "no permissions"}`, async ({
    page,
  }) => {
    let overviewRequests = 0
    await page.addInitScript(() => localStorage.setItem("access_token", "test"))
    await page.routeWebSocket("**/api/v1/rpc/ws", () => {})
    await page.route("**/api/v1/**", async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path.endsWith("/users/me"))
        return route.fulfill({
          json: mockUser({
            id: "reader",
            email: "reader@example.com",
            is_active: true,
            is_superuser: false,
            permissions,
          }),
        })
      if (path.endsWith("/printer-dashboard/")) {
        overviewRequests++
        return route.fulfill({
          json: {
            count: 1,
            live_available: true,
            data: [
              mockPrinter({
                id: "printer",
                name: "Workshop",
                connection: "unknown",
                state: "unknown",
                progress: null,
                temperatures: [],
              }),
            ],
          },
        })
      }
      if (path.endsWith("/printer-dashboard/groups"))
        return route.fulfill({ json: [] })
      return mockApiFallback(route)
    })
    await page.goto("/printer-dashboard")
    if (permissions.length) {
      await expect(
        page
          .locator("[data-slot=sidebar]")
          .getByRole("link", { name: "Printers", exact: true }),
      ).toBeVisible()
      await expect(
        page.getByLabel("View Workshop", { exact: true }),
      ).toBeDisabled()
      await expect(page.getByRole("dialog")).toHaveCount(0)
    } else {
      await expect(
        page.getByText("You do not have permission to view printers."),
      ).toBeVisible()
      await expect(
        page
          .locator("[data-slot=sidebar]")
          .getByRole("link", { name: "Printers", exact: true }),
      ).toHaveCount(0)
      expect(overviewRequests).toBe(0)
    }
  })
}
