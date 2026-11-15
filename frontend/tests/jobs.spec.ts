import { expect, type Page, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"
import { rowAction } from "./utils/rowActions"

test.use({ storageState: { cookies: [], origins: [] } })

async function setup(page: Page, superuser = true) {
  const job = {
    id: "job-one",
    handler: "webhook",
    actor: "admin",
    status: "queued",
    attempts: 0,
    max_attempts: 3,
    created_at: 1700000000,
    started_at: null,
    finished_at: null,
    retry_at: null,
    error: null,
  }
  let rules: Record<string, unknown>[] = []
  let schedules: Record<string, unknown>[] = []
  let dispatches = 0
  let created: Record<string, unknown> | null = null
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "test-jobs"),
  )
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const method = request.method()
    if (path.endsWith("/users/me"))
      return route.fulfill({
        json: mockUser({
          id: "admin",
          email: "admin@example.com",
          is_active: true,
          is_superuser: superuser,
          permissions: [],
        }),
      })
    if (path.endsWith("/jobs/handlers"))
      return route.fulfill({ json: ["webhook", "maintenance.cleanup"] })
    if (path.endsWith("/jobs/events"))
      return route.fulfill({ json: ["apps.created"] })
    if (path.endsWith("/jobs/schedules") && method === "POST") {
      const schedule = {
        ...request.postDataJSON(),
        id: "schedule-one",
        revision: 1,
        last_job_id: null,
      }
      schedules.push(schedule)
      return route.fulfill({ status: 201, json: schedule })
    }
    if (path.endsWith("/jobs/schedules"))
      return route.fulfill({ json: schedules })
    if (path.endsWith("/jobs/schedules/schedule-one")) {
      if (method === "DELETE") {
        schedules = []
        return route.fulfill({ json: { message: "Deleted" } })
      }
      schedules = [
        {
          ...request.postDataJSON(),
          id: "schedule-one",
          revision: 2,
          last_job_id: null,
        },
      ]
      return route.fulfill({ json: schedules[0] })
    }
    if (path.endsWith("/jobs/rules") && method === "POST") {
      const rule = { ...request.postDataJSON(), id: "rule-one" }
      rules.push(rule)
      return route.fulfill({ status: 201, json: rule })
    }
    if (path.endsWith("/jobs/rules")) return route.fulfill({ json: rules })
    if (path.endsWith("/jobs/rules/rule-one")) {
      if (method === "DELETE") {
        rules = []
        return route.fulfill({ json: { message: "Rule deleted" } })
      }
      rules = [{ ...request.postDataJSON(), id: "rule-one" }]
      return route.fulfill({ json: rules[0] })
    }
    if (path.endsWith("/jobs/job-one/dispatch")) {
      dispatches++
      return route.fulfill({ json: job })
    }
    if (path.endsWith("/jobs/job-one")) return route.fulfill({ json: job })
    if (path.endsWith("/jobs/") && method === "POST") {
      created = request.postDataJSON()
      return route.fulfill({ status: 201, json: job })
    }
    if (path.endsWith("/jobs/")) return route.fulfill({ json: [job] })
    return mockApiFallback(route)
  })
  return {
    job,
    getRules: () => rules,
    getSchedules: () => schedules,
    getDispatches: () => dispatches,
    getCreated: () => created,
  }
}

test("job details redispatch and live terminal status", async ({ page }) => {
  const mock = await setup(page)
  await page.goto("/jobs")
  await page.getByRole("button", { name: "job-one", exact: true }).click()
  const panel = page.getByRole("dialog")
  await expect(panel.getByText("admin", { exact: true })).toBeVisible()
  await panel.getByRole("button", { name: "Redispatch job" }).click()
  await expect.poll(mock.getDispatches).toBe(1)
  mock.job.status = "succeeded"
  await expect(panel.getByText("succeeded", { exact: true })).toBeVisible({
    timeout: 10000,
  })
  await expect(
    panel.getByRole("button", { name: "Redispatch job" }),
  ).toHaveCount(0)
})

test("create disable delete rule", async ({ page }) => {
  const mock = await setup(page)
  await page.goto("/jobs")
  await page.getByRole("tab", { name: "Event rules" }).click()
  await page.getByRole("button", { name: "New event rule" }).click()
  await page.getByLabel("Name", { exact: true }).fill("New apps")
  await page.getByLabel("Webhook URL").fill("https://example.com/hook")
  await page.getByRole("button", { name: /^Advanced/ }).click()
  await page.getByLabel("Conditions").fill('{"app_id":"paintport"}')
  await page.getByRole("button", { name: "Save rule" }).click()
  await expect(
    page.getByRole("cell", { name: "New apps", exact: true }),
  ).toBeVisible()
  expect(mock.getRules()[0].conditions).toEqual({ app_id: "paintport" })
  await rowAction(page, "Edit")
  await page.getByLabel("Enabled", { exact: true }).uncheck()
  await page.getByRole("button", { name: "Save rule" }).click()
  await expect(page.getByText("disabled", { exact: true })).toBeVisible()
  await rowAction(page, "Delete")
  await page.getByRole("button", { name: "Delete rule", exact: true }).click()
  await expect(page.getByText("No event rules yet.")).toBeVisible()
})

test("validate data before job creation", async ({ page }) => {
  const mock = await setup(page)
  await page.goto("/jobs")
  await page.getByRole("button", { name: "New job", exact: true }).click()
  await page.getByLabel("Webhook URL").fill("https://example.com/hook")
  await page.getByRole("button", { name: /^Advanced/ }).click()
  await page.getByLabel("Data", { exact: true }).fill("[]")
  await page.getByRole("button", { name: "Create job" }).click()
  await expect(
    page.getByRole("alert").filter({ hasText: "JSON object" }),
  ).toBeVisible()
  expect(mock.getCreated()).toBeNull()
  await page.getByLabel("Data", { exact: true }).fill('{"message":"Hello"}')
  await page.getByRole("button", { name: "Create job" }).click()
  await expect(page.getByRole("heading", { name: "Job details" })).toBeVisible()
  expect(mock.getCreated()).toMatchObject({
    handler: "webhook",
    payload: {
      config: { url: "https://example.com/hook" },
      data: { message: "Hello" },
    },
  })
})

test("deny non-superusers", async ({ page }) => {
  await setup(page, false)
  await page.goto("/jobs")
  await expect(page).toHaveURL(/\/$/)
  await expect(
    page.getByRole("link", { name: "Jobs", exact: true }),
  ).toHaveCount(0)
})

test("recoverable query error", async ({ page }) => {
  await setup(page)
  await page.route(/\/api\/v1\/jobs\/(?:\?.*)?$/, (route) =>
    route.fulfill({ status: 503, json: { detail: "Unavailable" } }),
  )
  await page.goto("/jobs")
  await expect(page.getByText("Unable to load jobs.")).toBeVisible({
    timeout: 15000,
  })
  await expect(
    page.getByRole("button", { name: "Retry", exact: true }),
  ).toBeVisible()
})

test("create pause and delete a cleanup schedule", async ({ page }) => {
  const mock = await setup(page)
  await page.goto("/jobs")
  await page.getByRole("tab", { name: "Schedules", exact: true }).click()
  await page.getByRole("button", { name: "New schedule", exact: true }).click()
  await page.getByLabel("Name", { exact: true }).fill("Daily cleanup")
  await expect(page.getByLabel("Handler", { exact: true })).toHaveValue(
    "maintenance.cleanup",
  )
  await page.getByLabel("Keep successful jobs (days)").fill("14")
  await page.getByRole("button", { name: "Save schedule", exact: true }).click()
  await expect(
    page.getByRole("cell", { name: "Daily cleanup", exact: true }),
  ).toBeVisible()
  expect(mock.getSchedules()[0]).toMatchObject({
    interval_seconds: 86400,
    payload: { config: { succeeded_days: 14, failed_days: 90 } },
  })
  await rowAction(page, "Pause")
  await expect(page.getByText("paused", { exact: true })).toBeVisible()
  await rowAction(page, "Resume")
  await page.getByRole("button", { name: /^Actions for schedule/ }).click()
  await expect(
    page.getByRole("menuitem", { name: "Pause", exact: true }),
  ).toBeVisible()
  await page.keyboard.press("Escape")
  await rowAction(page, "Delete")
  await page
    .getByRole("button", { name: "Delete schedule", exact: true })
    .click()
  await expect(page.getByText("No schedules yet.")).toBeVisible()
})
