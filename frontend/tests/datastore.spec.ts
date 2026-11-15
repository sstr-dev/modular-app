import { expect, type Page, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"
import { acceptConfirm, dismissConfirm } from "./utils/confirm"

test.use({ storageState: { cookies: [], origins: [] } })

async function mockStore(page: Page, superuser = true) {
  const store = new Map<string, Map<string, unknown>>([
    [
      "plugin.settings",
      new Map<string, unknown>([
        ["nullable", null],
        ["config", { enabled: true }],
      ]),
    ],
  ])
  let writes = 0
  let failRead = false
  let failWrite = false
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "datastore-test"),
  )
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (path.endsWith("/users/me")) {
      await route.fulfill({
        json: mockUser({
          id: "user",
          email: "admin@example.com",
          is_active: true,
          is_superuser: superuser,
          permissions: [],
        }),
      })
      return
    }
    if (!path.includes("/datastore/")) {
      await mockApiFallback(route)
      return
    }
    const namespace = url.searchParams.get("namespace") ?? ""
    const key = url.searchParams.get("key")
    if (request.method() === "GET") {
      if (failRead) {
        await route.fulfill({ status: 500, json: { detail: "Read failed" } })
        return
      }
      if (path.endsWith("/list"))
        await route.fulfill({ json: { namespaces: [...store.keys()].sort() } })
      else
        await route.fulfill({
          json: {
            namespace,
            key,
            value:
              key === null
                ? Object.fromEntries(store.get(namespace) ?? [])
                : store.get(namespace)?.get(key),
          },
        })
      return
    }
    writes++
    if (failWrite) {
      await route.fulfill({ status: 500, json: { detail: "Write failed" } })
      return
    }
    if (path.endsWith("/namespace")) {
      if (request.method() === "POST") {
        if (!store.has(namespace)) store.set(namespace, new Map())
        await route.fulfill({ json: { namespaces: [namespace] } })
      } else {
        store.delete(namespace)
        await route.fulfill({ json: { count: 1 } })
      }
    } else if (request.method() === "POST") {
      const body = request.postDataJSON()
      if (!store.has(body.namespace)) store.set(body.namespace, new Map())
      store.get(body.namespace)?.set(body.key, body.value)
      await route.fulfill({ json: body })
    } else {
      const values = store.get(namespace)
      const count =
        key === null ? (values?.size ?? 0) : Number(values?.has(key))
      if (key === null) values?.clear()
      else values?.delete(key)
      await route.fulfill({ json: { count } })
    }
  })
  return {
    store,
    writes: () => writes,
    failRead: (value: boolean) => {
      failRead = value
    },
    failWrite: (value: boolean) => {
      failWrite = value
    },
  }
}

async function openNamespace(page: Page) {
  await page.goto("/datastore")
  await page
    .getByRole("navigation", { name: "Namespaces" })
    .getByRole("button", { name: "plugin.settings", exact: true })
    .click()
}

test("creates namespace and persists JSON values including null", async ({
  page,
}) => {
  const backend = await mockStore(page)
  await page.goto("/datastore")
  await page.getByLabel("New namespace", { exact: true }).fill("module.test")
  await page.getByRole("button", { name: "Create namespace" }).click()
  await expect(page.getByText("This namespace is empty.")).toBeVisible()
  await page.getByLabel("Key", { exact: true }).fill("item/key & name")
  await page.getByLabel("Value (JSON)").fill('{"nested":[true,42,null]}')
  await page.getByRole("button", { name: "Save value" }).click()
  await expect(page.getByLabel("Key", { exact: true })).toBeDisabled()
  expect(backend.store.get("module.test")?.get("item/key & name")).toEqual({
    nested: [true, 42, null],
  })
  await page.getByLabel("Value (JSON)").fill("null")
  await page.getByRole("button", { name: "Save value" }).click()
  await expect(page.getByRole("button", { name: "Save value" })).toBeEnabled()
  expect(backend.store.get("module.test")?.get("item/key & name")).toBeNull()
  await page.reload()
  await page
    .getByRole("navigation", { name: "Namespaces" })
    .getByRole("button", { name: "module.test" })
    .click()
  await page
    .getByRole("group", { name: "Keys" })
    .getByRole("button", { name: "item/key & name" })
    .click()
  await expect(page.getByLabel("Value (JSON)")).toHaveValue("null")
})

test("rejects invalid JSON and nonfinite values without writes", async ({
  page,
}) => {
  const backend = await mockStore(page)
  await openNamespace(page)
  await page.getByLabel("Key", { exact: true }).fill("invalid")
  for (const value of ["{", "1e400"]) {
    await page.getByLabel("Value (JSON)").fill(value)
    await page.getByRole("button", { name: "Save value" }).click()
    await expect(page.getByRole("alert")).toContainText("Enter valid JSON")
  }
  expect(backend.writes()).toBe(0)
})

test("confirms deletions and distinguishes clearing from deleting namespace", async ({
  page,
}) => {
  const backend = await mockStore(page)
  await openNamespace(page)
  await page
    .getByRole("group", { name: "Keys" })
    .getByRole("button", { name: "nullable", exact: true })
    .click()
  await expect(page.getByLabel("Value (JSON)")).toHaveValue("null")
  await page.getByRole("button", { name: "Delete value", exact: true }).click()
  await dismissConfirm(page, /^Delete “nullable”/)
  expect(backend.writes()).toBe(0)
  await page.getByRole("button", { name: "Delete value", exact: true }).click()
  await acceptConfirm(page, /^Delete “nullable”/, "Delete value")
  await expect(
    page
      .getByRole("group", { name: "Keys" })
      .getByRole("button", { name: "nullable", exact: true }),
  ).toHaveCount(0)
  await page.getByRole("button", { name: "Clear values" }).click()
  await acceptConfirm(page, /^Delete all values/, "Delete values")
  await expect(page.getByText("This namespace is empty.")).toBeVisible()
  expect(backend.store.has("plugin.settings")).toBe(true)
  await page
    .getByRole("button", { name: "Delete namespace", exact: true })
    .click()
  await acceptConfirm(page, /^Delete namespace/, "Delete namespace")
  await expect(page.getByText("Select or create a namespace.")).toBeVisible()
  expect(backend.store.has("plugin.settings")).toBe(false)
})

test("preserves edits on cancelled navigation and failed save", async ({
  page,
}) => {
  const backend = await mockStore(page)
  await openNamespace(page)
  await page.getByLabel("Key", { exact: true }).fill("draft")
  await page.getByLabel("Value (JSON)").fill('"keep me"')
  await page.getByRole("button", { name: "New value", exact: true }).click()
  await dismissConfirm(page, "Discard unsaved datastore changes?")
  await expect(page.getByLabel("Key", { exact: true })).toHaveValue("draft")
  backend.failWrite(true)
  await page.getByRole("button", { name: "Save value" }).click()
  await expect(page.getByRole("alert")).toBeVisible()
  await expect(page.getByLabel("Value (JSON)")).toHaveValue('"keep me"')
  expect(backend.store.get("plugin.settings")?.has("draft")).toBe(false)
})

test("shows read errors with retry", async ({ page }) => {
  const backend = await mockStore(page)
  backend.failRead(true)
  await page.goto("/datastore")
  await expect(page.getByRole("alert")).toContainText(
    "Unable to load namespaces",
    { timeout: 15000 },
  )
  backend.failRead(false)
  await page.getByRole("button", { name: "Retry", exact: true }).click()
  await expect(
    page
      .getByRole("navigation", { name: "Namespaces" })
      .getByRole("button", { name: "plugin.settings" }),
  ).toBeVisible()
})

test("non-superusers cannot open the page or see its menu entry", async ({
  page,
}) => {
  await mockStore(page, false)
  await page.goto("/datastore")
  await expect(page).toHaveURL(/\/$/)
  await expect(
    page.getByRole("link", { name: "Datastore", exact: true }),
  ).toHaveCount(0)
  await expect(
    page.getByRole("heading", { name: "Datastore", exact: true }),
  ).toHaveCount(0)
})
