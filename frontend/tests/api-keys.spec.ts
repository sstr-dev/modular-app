import { expect, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"

test.use({
  storageState: { cookies: [], origins: [] },
  launchOptions: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH
    ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH }
    : {},
})

const user = mockUser({
  id: "a82f5594-2eaf-41e0-88ca-c243cb4a4d2d",
  email: "admin@example.com",
  is_active: true,
  is_superuser: true,
  full_name: "Test Admin",
})
const rawKey = "test-only-api-key-shown-once"
const corsHeaders = {
  "access-control-allow-origin": "*",
  "access-control-allow-headers": "*",
  "access-control-allow-methods": "GET, POST, PATCH, DELETE, OPTIONS",
}

async function mockApi(page: import("@playwright/test").Page, admin = true) {
  let keys: Record<string, unknown>[] = []
  const requests: { method: string; body: Record<string, unknown> | null }[] =
    []
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "test-bearer-token"),
  )
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request()
    if (request.method() === "OPTIONS") {
      return route.fulfill({ headers: corsHeaders, status: 204 })
    }
    expect(request.headers()["x-api-key"]).toBeUndefined()
    const path = new URL(request.url()).pathname
    if (path === "/api/v1/users/me") {
      return route.fulfill({
        headers: corsHeaders,
        json: { ...user, is_superuser: admin },
      })
    }
    if (path === "/api/v1/users/")
      return route.fulfill({ json: { data: [user], count: 1 } })
    if (path.startsWith("/api/v1/api-keys/")) {
      const method = request.method()
      const body = request.postDataJSON() as Record<string, unknown> | null
      requests.push({ method, body })
      if (method === "POST") {
        const key = {
          id: 1,
          name: "",
          prefix: "test-prefix",
          created_at: "2026-10-17T10:00:00Z",
          last_used_at: null,
          expires_at: null,
          is_active: true,
          user_id: user.id,
          ...body,
        }
        keys = [key]
        return route.fulfill({
          headers: corsHeaders,
          json: { ...key, key: rawKey },
        })
      }
      if (method === "PATCH") {
        keys = keys.map((key) => ({ ...key, ...body }))
        return route.fulfill({ headers: corsHeaders, json: keys[0] })
      }
      if (method === "DELETE") {
        keys = []
        return route.fulfill({
          headers: corsHeaders,
          json: { message: "API key revoked" },
        })
      }
      return route.fulfill({
        headers: corsHeaders,
        json: { data: keys, count: keys.length },
      })
    }
    return mockApiFallback(route)
  })
  return requests
}

test("create, reveal once, edit and revoke an API key", async ({ page }) => {
  const requests = await mockApi(page)
  let copiedKey = ""
  await page.exposeFunction("recordTestCopy", (value: string) => {
    copiedKey = value
  })
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: (value: string) =>
          (
            window as unknown as {
              recordTestCopy: (text: string) => Promise<void>
            }
          ).recordTestCopy(value),
      },
    })
  })
  await page.goto("/keys")
  await expect(page.locator("[data-page-title]")).toHaveText("API Keys")
  await expect(
    page.getByRole("navigation", { name: "breadcrumb" }).getByRole("link", {
      name: "API Keys",
      exact: true,
      current: "page",
    }),
  ).toBeVisible()
  await page.getByRole("button", { name: "Add API Key" }).click()
  await page.getByLabel("Name", { exact: true }).fill("Test integration")
  await page.getByLabel("Allowed IPs").fill("not-an-ip")
  await page.getByRole("button", { name: "Create", exact: true }).click()
  await expect(
    page.getByText("Enter valid IP addresses or CIDRs, separated by commas"),
  ).toBeVisible()
  expect(requests.filter((request) => request.method === "POST")).toHaveLength(
    0,
  )
  await page.getByLabel("Allowed IPs").fill("192.0.2.0/24, 2001:db8::/32")
  await page.getByRole("button", { name: "Create", exact: true }).click()
  await expect(page.getByTestId("created-api-key")).toHaveText(rawKey)
  await page.getByRole("button", { name: "Copy", exact: true }).click()
  await expect.poll(() => copiedKey).toBe(rawKey)
  await page.keyboard.press("Escape")
  await expect(page.getByTestId("created-api-key")).toBeVisible()
  await page.getByRole("button", { name: "Done", exact: true }).click()
  await expect(page.getByText(rawKey)).toHaveCount(0)
  await expect(
    page.getByRole("cell", { name: "Test integration", exact: true }),
  ).toBeVisible()

  await page
    .getByRole("button", { name: "Actions for Test integration" })
    .click()
  await page.getByRole("menuitem", { name: "Edit API Key" }).click()
  await page.getByLabel("Name", { exact: true }).fill("Renamed integration")
  await page.getByRole("button", { name: "Save", exact: true }).click()
  await expect(
    page.getByRole("cell", { name: "Renamed integration", exact: true }),
  ).toBeVisible()
  const patch = requests.find((request) => request.method === "PATCH")
  expect(Object.keys(patch?.body ?? {}).sort()).toEqual([
    "allowed_ips",
    "name",
    "role",
  ])

  await page
    .getByRole("button", { name: "Actions for Renamed integration" })
    .click()
  await page.getByRole("menuitem", { name: "Revoke API Key" }).click()
  await page.getByRole("button", { name: "Revoke", exact: true }).click()
  await expect(
    page.getByRole("cell", { name: "Renamed integration", exact: true }),
  ).toHaveCount(0)
  await page.getByRole("button", { name: "Add API Key" }).click()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("")
  await expect(page.getByText(rawKey)).toHaveCount(0)
})

test("ordinary users cannot open key management", async ({ page }) => {
  const requests = await mockApi(page, false)
  await page.goto("/keys")
  await expect(page).toHaveURL(/\/$/)
  await expect(
    page.getByRole("link", { name: "API Keys", exact: true }),
  ).toHaveCount(0)
  expect(requests).toHaveLength(0)
})

test("creation errors keep the form available", async ({ page }) => {
  await mockApi(page)
  await page.route("**/api/v1/api-keys/", async (route) => {
    if (route.request().method() === "POST") {
      return route.fulfill({
        headers: corsHeaders,
        status: 422,
        json: { detail: "Invalid allowed IPs" },
      })
    }
    return route.fallback()
  })
  await page.goto("/keys")
  await page.getByRole("button", { name: "Add API Key" }).click()
  await page.getByLabel("Name", { exact: true }).fill("Retry me")
  await page.getByRole("button", { name: "Create", exact: true }).click()
  await expect(
    page.getByText("Invalid allowed IPs", { exact: true }),
  ).toBeVisible()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Retry me")
  await expect(
    page.getByRole("button", { name: "Create", exact: true }),
  ).toBeEnabled()
})
