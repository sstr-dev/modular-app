import { expect, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"

test.use({ storageState: { cookies: [], origins: [] } })
test("task panel follows state independently of list filters", async ({
  page,
}) => {
  let finished = false
  const task = {
    id: "task",
    name: "Example task",
    state: "active",
    created_at: 1,
    updated_at: 2,
    progress: 40,
    attempt: 0,
  }
  await page.addInitScript(() => localStorage.setItem("access_token", "test"))
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith("/users/me"))
      return route.fulfill({
        json: mockUser({
          id: "user",
          email: "test@example.com",
          is_active: true,
          is_superuser: true,
          permissions: [],
        }),
      })
    if (path.endsWith("/workers/tasks/task"))
      return route.fulfill({
        json: {
          ...task,
          state: finished ? "succeeded" : "active",
          progress: finished ? 100 : 40,
        },
      })
    if (path.includes("/workers/tasks"))
      return route.fulfill({
        json: {
          data: finished ? [] : [task],
          count: finished ? 0 : 1,
          retention_seconds: 3600,
        },
      })
    if (path.endsWith("/workers/"))
      return route.fulfill({
        json: {
          workers: [],
          observed_at: 1,
          events_url: "",
          retention_seconds: 3600,
        },
      })
    return mockApiFallback(route)
  })
  await page.goto("/workers")
  await page.getByLabel("Status", { exact: true }).selectOption("active")
  await page.getByRole("button", { name: "Task details", exact: true }).click()
  const panel = page.getByRole("dialog")
  await expect(panel.getByRole("progressbar")).toHaveAttribute(
    "aria-valuenow",
    "40",
  )
  finished = true
  await expect(panel.getByText("succeeded", { exact: true })).toBeVisible({
    timeout: 10000,
  })
  await page.keyboard.press("Escape")
  await page.reload()
  await expect(page.getByLabel("Status", { exact: true })).toHaveValue("active")
})

test("application panel closes back to the catalog", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("access_token", "test"))
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith("/users/me"))
      return route.fulfill({
        json: mockUser({
          id: "user",
          email: "test@example.com",
          is_active: true,
          is_superuser: true,
          permissions: [],
        }),
      })
    if (path.endsWith("/apps/sample/jobs"))
      return route.fulfill({ json: { data: [], count: 0 } })
    if (path.endsWith("/apps/"))
      return route.fulfill({
        json: {
          data: [
            {
              id: "sample",
              name: "Sample app",
              description: "Example",
              category: "Apps",
              install_method: "upload",
              is_enabled: true,
              version: null,
            },
          ],
          count: 1,
        },
      })
    return mockApiFallback(route)
  })
  await page.goto("/apps")
  const card = page.getByRole("button", { name: /Sample app/ })
  await card.click()
  await expect(
    page
      .getByRole("dialog")
      .getByRole("heading", { name: "Jobs", exact: true }),
  ).toBeVisible()
  // Focus a control without a tooltip, so Escape targets the panel itself.
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Close", exact: true })
    .focus()
  await expect(page.getByRole("tooltip")).toHaveCount(0)
  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(card).toBeFocused()
})
