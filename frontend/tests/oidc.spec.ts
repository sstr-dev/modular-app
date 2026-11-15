import { expect, type Page, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"

test.use({ storageState: { cookies: [], origins: [] } })

async function mockOIDC(page: Page, writable = true, failSave = false) {
  const writes: Record<string, unknown>[] = []
  let settings = {
    id: 1,
    slug: "authentik",
    callback_url: "http://localhost/api/v1/oidc/authentik/callback",
    discovery_url: null,
    icon_url: null,
    enabled: false,
    issuer_url: "https://identity.example",
    client_id: "app",
    scopes: "openid email profile",
    button_text: "Login with SSO",
    auto_create_users: false,
    groups_claim: "groups",
    group_role_mapping: {},
    client_secret_set: true,
    available_roles: [{ key: "reader", name: "Reader" }],
  }
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "oidc-test"),
  )
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path.endsWith("/users/me"))
      return route.fulfill({
        json: mockUser({
          id: "oidc-user",
          email: "oidc@example.com",
          is_active: true,
          is_superuser: false,
          permissions: writable ? ["oidc:read", "oidc:write"] : ["oidc:read"],
        }),
      })
    if (path.endsWith("/oidc/providers") && request.method() === "GET")
      return route.fulfill({
        json: {
          callback_url_template: "http://localhost/api/v1/oidc/{slug}/callback",
          providers: [settings],
          available_roles: settings.available_roles,
        },
      })
    if (path.endsWith("/oidc/providers/1")) {
      if (request.method() === "PUT") {
        const body = request.postDataJSON()
        writes.push(body)
        if (failSave)
          return route.fulfill({
            status: 503,
            json: { detail: "OIDC secret encryption is not configured" },
          })
        const { client_secret, clear_client_secret, ...configuration } = body
        settings = {
          ...settings,
          ...configuration,
          client_secret_set: clear_client_secret
            ? false
            : !!client_secret || settings.client_secret_set,
        }
      }
      return route.fulfill({ json: settings })
    }
    return mockApiFallback(route)
  })
  await page.goto("/oidc")
  await page
    .getByRole("button", { name: writable ? "Edit" : "View", exact: true })
    .click()
  await expect(page.getByLabel("Client ID", { exact: true })).toHaveValue("app")
  return writes
}

test("saves group mappings without replacing the stored secret", async ({
  page,
}) => {
  const writes = await mockOIDC(page)
  await expect(page.getByLabel("Client secret", { exact: true })).toHaveValue(
    "",
  )
  await page.getByLabel("Automatically create users on first sign-in").check()
  await page.getByRole("button", { name: "Add group mapping" }).click()
  await page.getByLabel("External group 1").fill("team")
  await page.getByRole("combobox", { name: "Roles for group 1" }).click()
  await page.getByRole("option", { name: "Reader", exact: true }).click()
  await page.keyboard.press("Escape")
  await page.getByRole("button", { name: "Save settings" }).click()
  await expect(page.getByText("OIDC settings saved")).toBeVisible()
  expect(writes[0].group_role_mapping).toEqual({ team: ["reader"] })
  expect(writes[0].auto_create_users).toBe(true)
  expect(writes[0]).not.toHaveProperty("client_secret")
  await page.getByLabel("Remove stored client secret").check()
  await page.getByRole("button", { name: "Save settings" }).click()
  await expect(page.getByText("No client secret stored.")).toBeVisible()
  expect(writes[1].clear_client_secret).toBe(true)
})

test("read-only permission disables editing", async ({ page }) => {
  const writes = await mockOIDC(page, false)
  await expect(page.getByLabel("Client ID", { exact: true })).toBeDisabled()
  await expect(
    page.getByRole("button", { name: "Add group mapping" }),
  ).toBeDisabled()
  await expect(page.getByRole("button", { name: "Save settings" })).toHaveCount(
    0,
  )
  expect(writes).toHaveLength(0)
})

test("save errors preserve the draft", async ({ page }) => {
  await mockOIDC(page, true, true)
  await page.getByLabel("Client ID", { exact: true }).fill("changed-app")
  await page.getByRole("button", { name: "Save settings" }).click()
  await expect(page.getByRole("alert")).toContainText(
    "OIDC secret encryption is not configured",
  )
  await expect(page.getByLabel("Client ID", { exact: true })).toHaveValue(
    "changed-app",
  )
})

test("previews callback from slug before saving", async ({ page }) => {
  await mockOIDC(page)
  await page.getByLabel("Slug", { exact: true }).fill("company-sso")
  await expect(page.getByLabel("Callback URL", { exact: true })).toHaveValue(
    "http://localhost/api/v1/oidc/company-sso/callback",
  )
})
