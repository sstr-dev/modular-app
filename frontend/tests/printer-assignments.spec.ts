import { expect, type Page, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"

test.use({ storageState: { cookies: [], origins: [] } })

async function setup(page: Page) {
  const existing = {
    id: "existing-instance",
    plugin: "moonraker",
    name: "First",
    enabled: false,
    config: { printer_id: "p1", report_interval: 90 },
    allowed_actions: ["moonraker.info"],
  }
  const unrelated = {
    id: "other-instance",
    plugin: "example",
    config: { label: "Keep this" },
    allowed_actions: ["example.echo"],
  }
  let agent = {
    id: "agent1",
    name: "Workshop agent",
    agent_type: "generic",
    enabled: true,
    online: true,
    config_revision: 1,
    applied_revision: 1,
    config_error: null,
    last_seen_at: null,
    capabilities: { moonraker: ["moonraker.info"] },
    configuration: { instances: [existing, unrelated], heartbeat_seconds: 30 },
  }
  const printers = Array.from({ length: 101 }, (_, index) => ({
    id: `p${index + 1}`,
    name:
      index === 0 ? "First" : index === 100 ? "Last" : `Printer ${index + 1}`,
    provider: "moonraker",
    provider_variant: index === 100 ? "creality_nexusp" : "default",
    group: "Lab",
  }))
  const writes: {
    revision: number
    configuration: typeof agent.configuration
  }[] = []
  const skips: number[] = []
  let fail = false
  await page.addInitScript(() => localStorage.setItem("access_token", "test"))
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.pathname.endsWith("/users/me"))
      return route.fulfill({
        json: mockUser({
          id: "admin",
          email: "admin@example.com",
          is_active: true,
          is_superuser: true,
          permissions: [],
        }),
      })
    if (url.pathname.includes("/printers/")) {
      const skip = Number(url.searchParams.get("skip"))
      skips.push(skip)
      return route.fulfill({
        json: {
          data: printers.slice(skip, skip + 100),
          count: printers.length,
        },
      })
    }
    if (url.pathname.endsWith("/agents/"))
      return route.fulfill({ json: [agent] })
    if (url.pathname.endsWith("/agents/agent1/messages"))
      return route.fulfill({ json: [] })
    if (url.pathname.endsWith("/agents/agent1/config")) {
      const body = request.postDataJSON()
      writes.push(body)
      if (fail) {
        agent = { ...agent, config_revision: 2 }
        return route.fulfill({
          status: 409,
          json: { detail: "Configuration revision conflict" },
        })
      }
      agent = {
        ...agent,
        configuration: body.configuration,
        config_revision: agent.config_revision + 1,
      }
      return route.fulfill({ json: agent })
    }
    if (url.pathname.endsWith("/agents/agent1"))
      return route.fulfill({ json: agent })
    return mockApiFallback(route)
  })
  await page.goto("/agents")
  await page.getByRole("button", { name: "Details", exact: true }).click()
  const assignments = page.getByRole("region", { name: "Printer assignments" })
  await expect(
    assignments.getByText("1 selected", { exact: true }),
  ).toBeVisible()
  return {
    assignments,
    writes,
    skips,
    existing,
    unrelated,
    fail: () => {
      fail = true
    },
  }
}

test("multi-select loads all pages and preserves existing instances and settings", async ({
  page,
}) => {
  const { assignments, writes, skips, existing, unrelated } = await setup(page)
  await assignments.getByLabel("Search printers").fill("Last")
  await expect(assignments.getByLabel(/Last/)).toBeVisible()
  expect(skips).toContain(100)
  await assignments
    .getByRole("button", { name: "Select all shown", exact: true })
    .click()
  await expect(
    assignments.getByText("2 selected", { exact: true }),
  ).toBeVisible()
  await assignments
    .getByRole("button", { name: "Save printer assignments" })
    .click()
  await expect(
    page.getByText("Printer assignments saved", { exact: true }),
  ).toBeVisible()
  expect(writes[0].revision).toBe(1)
  expect(writes[0].configuration.heartbeat_seconds).toBe(30)
  expect(writes[0].configuration.instances).toContainEqual(existing)
  expect(writes[0].configuration.instances).toContainEqual(unrelated)
  expect(writes[0].configuration.instances).toContainEqual(
    expect.objectContaining({
      plugin: "moonraker",
      enabled: true,
      config: { printer_id: "p101" },
    }),
  )
  await assignments.getByLabel("Search printers").fill("First")
  await assignments.getByRole("button", { name: "Deselect all shown" }).click()
  await assignments
    .getByRole("button", { name: "Save printer assignments" })
    .click()
  await expect.poll(() => writes.length).toBe(2)
  expect(
    writes[1].configuration.instances.map((item) => item.id),
  ).not.toContain(existing.id)
  expect(writes[1].configuration.instances).toContainEqual(unrelated)
  expect(writes[1].configuration.instances).toContainEqual(
    writes[0].configuration.instances[2],
  )
})

test("conflict preserves multi-selection until confirmed reload", async ({
  page,
}) => {
  const { assignments, fail } = await setup(page)
  await assignments.getByLabel("Search printers").fill("Last")
  await assignments
    .getByRole("button", { name: "Select all shown", exact: true })
    .click()
  fail()
  await assignments
    .getByRole("button", { name: "Save printer assignments" })
    .click()
  await expect(assignments.getByRole("alert")).toContainText(
    "your selection is preserved",
  )
  await expect(
    assignments.getByText("2 selected", { exact: true }),
  ).toBeVisible()
  await expect(
    assignments.getByRole("button", { name: "Save printer assignments" }),
  ).toBeDisabled()
  await assignments.getByRole("button", { name: "Reload assignments" }).click()
  await page.getByRole("button", { name: "Cancel", exact: true }).click()
  await expect(
    assignments.getByText("2 selected", { exact: true }),
  ).toBeVisible()
  await assignments.getByRole("button", { name: "Reload assignments" }).click()
  await page.getByRole("button", { name: "Discard and reload" }).click()
  await expect(
    assignments.getByText("1 selected", { exact: true }),
  ).toBeVisible()
})
