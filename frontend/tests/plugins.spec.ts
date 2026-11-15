import { expect, type Page, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"
import { acceptConfirm, dismissConfirm } from "./utils/confirm"

test.use({ storageState: { cookies: [], origins: [] } })

async function mockPlugins(
  page: Page,
  options: { superuser?: boolean; empty?: boolean; failStart?: boolean } = {},
) {
  let plugin = {
    id: "example",
    name: "Example",
    version: "1.0.0",
    description: "Test extension",
    author: "Example Team",
    homepage: "https://example.com/",
    license: "MIT",
    app_id: "sample",
    show_in_nav: false,
    enabled: false,
    status: "disabled",
    error: null as string | null,
    config: {} as Record<string, unknown>,
    config_schema: {
      type: "object",
      properties: { message: { type: "string" } },
    },
  }
  let mutations = 0
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "plugin-test"),
  )
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path.endsWith("/users/me")) {
      await route.fulfill({
        json: mockUser({
          id: "user",
          email: "test@example.com",
          is_active: true,
          is_superuser: options.superuser ?? true,
          permissions: [],
        }),
      })
      return
    }
    if (path.includes("/plugin-menu/")) {
      await route.fulfill({
        json: {
          data:
            plugin.show_in_nav && plugin.status === "running"
              ? [{ id: plugin.id, name: plugin.name, app_id: plugin.app_id }]
              : [],
        },
      })
      return
    }
    if (path.endsWith("/plugins/settings")) {
      await route.fulfill({
        json: { plugins_dir: "/data/plugins", errors: {} },
      })
      return
    }
    if (path.endsWith("/plugins/install")) {
      mutations += 1
      options.empty = false
      await route.fulfill({ json: { data: [plugin], count: 1 } })
      return
    }
    if (!path.includes("/plugins")) {
      await mockApiFallback(route)
      return
    }
    if (request.method() === "GET") {
      await route.fulfill({
        json: {
          data: options.empty ? [] : [plugin],
          count: options.empty ? 0 : 1,
        },
      })
      return
    }
    mutations++
    if (path.endsWith("/navigation")) {
      plugin = { ...plugin, show_in_nav: request.postDataJSON().show_in_nav }
    } else if (path.endsWith("/config")) {
      const config = request.postDataJSON().config
      if ("invalid" in config) {
        await route.fulfill({
          status: 422,
          json: { detail: "Invalid plugin configuration" },
        })
        return
      }
      plugin = { ...plugin, config }
    } else if (path.endsWith("/start")) {
      plugin = {
        ...plugin,
        enabled: true,
        status: options.failStart ? "error" : "running",
        error: options.failStart
          ? "Plugin could not start. Check backend logs and retry."
          : null,
      }
    } else if (path.endsWith("/stop"))
      plugin = { ...plugin, enabled: false, status: "disabled", error: null }
    await route.fulfill({ json: plugin })
  })
  return { mutations: () => mutations }
}

test("configure, start and stop a preinstalled plugin", async ({ page }) => {
  await mockPlugins(page)
  await page.goto("/plugins")
  await page.getByRole("button", { name: "Open Example details" }).click()
  await expect(page.getByRole("dialog")).toBeVisible()
  await page.getByLabel("Configuration (JSON)").fill('{"message":"hello"}')
  await expect(
    page.getByRole("button", { name: "Start plugin", exact: true }),
  ).toBeDisabled()
  await page.getByRole("button", { name: "Save configuration" }).click()
  await expect(
    page.getByRole("button", { name: "Start plugin", exact: true }),
  ).toBeEnabled()
  await page.getByRole("button", { name: "Start plugin", exact: true }).click()
  await expect(
    page.getByRole("dialog").getByText("running", { exact: true }),
  ).toBeVisible()
  await page.getByRole("button", { name: "Stop plugin", exact: true }).click()
  await dismissConfirm(page, /^Stop /)
  await expect(
    page.getByRole("dialog").getByText("running", { exact: true }),
  ).toBeVisible()
  await page.getByRole("button", { name: "Stop plugin", exact: true }).click()
  await acceptConfirm(page, /^Stop /, "Stop plugin")
  await expect(
    page.getByRole("dialog").getByText("disabled", { exact: true }),
  ).toBeVisible()
  await expect(page.getByLabel("Configuration (JSON)")).toHaveValue(/hello/)
})

test("invalid JSON and server validation preserve edits", async ({ page }) => {
  const backend = await mockPlugins(page)
  await page.goto("/plugins")
  await page.getByRole("button", { name: "Open Example details" }).click()
  for (const value of ["null", "[]", "{", '{"number":1e400}']) {
    await page.getByLabel("Configuration (JSON)").fill(value)
    await page.getByRole("button", { name: "Save configuration" }).click()
    await expect(page.getByRole("alert")).toContainText(
      "Enter a valid JSON object",
    )
  }
  expect(backend.mutations()).toBe(0)
  await page.getByLabel("Configuration (JSON)").fill('{"invalid":true}')
  await page.getByRole("button", { name: "Save configuration" }).click()
  await expect(page.getByRole("alert")).toContainText(
    "Invalid plugin configuration",
  )
  await expect(page.getByLabel("Configuration (JSON)")).toHaveValue(
    '{"invalid":true}',
  )
})

test("lifecycle errors expose retry instead of success", async ({ page }) => {
  await mockPlugins(page, { failStart: true })
  await page.goto("/plugins")
  await page.getByRole("button", { name: "Open Example details" }).click()
  await page.getByRole("button", { name: "Start plugin", exact: true }).click()
  await expect(page.getByRole("button", { name: "Retry start" })).toBeVisible()
  await expect(
    page.getByRole("dialog").getByText("error", { exact: true }),
  ).toBeVisible()
})

test("empty registry explains registration", async ({ page }) => {
  await mockPlugins(page, { empty: true })
  await page.goto("/plugins")
  await expect(
    page.getByRole("heading", { name: "No plugins installed" }),
  ).toBeVisible()
})

test("non-superusers cannot manage plugins", async ({ page }) => {
  await mockPlugins(page, { superuser: false })
  await page.goto("/plugins")
  await expect(page).toHaveURL(/\/$/)
  await expect(
    page.getByRole("link", { name: "Plugins", exact: true }),
  ).toHaveCount(0)
})

test("manifest metadata and navigation visibility", async ({ page }) => {
  await mockPlugins(page)
  await page.goto("/plugins")
  await page.getByRole("button", { name: "Open Example details" }).click()
  await expect(page.getByText("Example Team", { exact: true })).toBeVisible()
  await expect(page.getByText("MIT", { exact: true })).toBeVisible()
  await expect(
    page.getByRole("link", { name: "Visit website" }),
  ).toHaveAttribute("href", "https://example.com/")
  await page.getByRole("switch", { name: "Show in navigation" }).click()
  await expect(
    page.getByRole("switch", { name: "Show in navigation" }),
  ).toBeChecked()
  await expect(
    page.getByRole("button", { name: "Plugin apps", exact: true }),
  ).toHaveCount(0)
  await page.getByRole("button", { name: "Start plugin", exact: true }).click()
  await page.getByRole("button", { name: "Close", exact: true }).click()
  await page.getByRole("button", { name: "Plugin apps", exact: true }).click()
  await expect(
    page.getByRole("link", { name: "Example", exact: true }),
  ).toHaveAttribute("href", /app=sample/)
  await page.getByRole("button", { name: "Open Example details" }).click()
  await page.getByRole("switch", { name: "Show in navigation" }).click()
  await page.getByRole("button", { name: "Close", exact: true }).click()
  await expect(
    page.getByRole("button", { name: "Plugin apps", exact: true }),
  ).toHaveCount(0)
})

test("install a plugin ZIP without restarting", async ({ page }) => {
  await mockPlugins(page, { empty: true })
  await page.goto("/plugins")
  await expect(page.getByText("No plugins installed")).toBeVisible()
  await expect(page.getByText("/data/plugins", { exact: true })).toBeVisible()
  await page.getByLabel("Plugin ZIP").setInputFiles({
    name: "example.zip",
    mimeType: "application/zip",
    buffer: Buffer.from("mock archive"),
  })
  await page
    .getByRole("button", { name: "Install plugin", exact: true })
    .click()
  await expect(
    page.getByRole("heading", { name: "Example", exact: true }),
  ).toBeVisible()
  await expect(page.getByText("No plugins installed")).toHaveCount(0)
})

test("saved filters persist and can be deleted", async ({ page }) => {
  await mockPlugins(page)
  await page.goto("/plugins")
  await page.getByLabel("Search plugins").fill("missing")
  await page.getByLabel("Filter name").fill("My filter")
  await page.getByRole("button", { name: "Save filter", exact: true }).click()
  await page.getByRole("button", { name: "Reset filters" }).click()
  await expect(
    page.getByRole("button", { name: "Open Example details" }),
  ).toBeVisible()
  await page.getByLabel("Saved filters").selectOption("My filter")
  await page.reload()
  await expect(page.getByLabel("Search plugins")).toHaveValue("missing")
  await expect(
    page.getByRole("button", { name: "Open Example details" }),
  ).toHaveCount(0)
  await page.getByLabel("Saved filters").selectOption("My filter")
  await page.getByRole("button", { name: "Delete filter" }).click()
  await page.reload()
  await expect(page.getByLabel("Saved filters").locator("option")).toHaveCount(
    1,
  )
})

test("detail panel protects edits and restores keyboard focus", async ({
  page,
}) => {
  await mockPlugins(page)
  await page.goto("/plugins")
  const trigger = page.getByRole("button", { name: "Open Example details" })
  await trigger.click()
  await page.getByLabel("Configuration (JSON)").fill('{"message":"unsaved"}')
  await page.keyboard.press("Escape")
  await dismissConfirm(page, "Discard unsaved plugin configuration?")
  await expect(page.getByRole("dialog")).toBeVisible()
  await expect(page.getByLabel("Configuration (JSON)")).toHaveValue(/unsaved/)
  await page.keyboard.press("Escape")
  await acceptConfirm(page, "Discard unsaved plugin configuration?", "Discard")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(trigger).toBeFocused()
})
