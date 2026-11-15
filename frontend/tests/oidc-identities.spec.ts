import { expect, type Page, test } from "@playwright/test"
import { mockApiFallback, mockUser } from "./utils/apiMocks"
import { acceptConfirm } from "./utils/confirm"

test.use({ storageState: { cookies: [], origins: [] } })

async function mockIdentities(page: Page, canUnlink = true) {
  let linked = false
  let completed = 0
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "local-session"),
  )
  await page.route("https://identity.example/**", (route) =>
    route.fulfill({ body: "Provider login" }),
  )
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith("/users/me"))
      return route.fulfill({
        json: mockUser({
          id: "local-user",
          email: "local@example.com",
          is_active: true,
          is_superuser: false,
          is_service_account: false,
          permissions: [],
        }),
      })
    if (path.endsWith("/app-settings/public-info"))
      return route.fulfill({
        json: {
          app_name: "Workshop",
          public_url: null,
          default_language: "en",
          default_timezone: "UTC",
          auth_mode: "required",
          password_login_enabled: true,
          registration_enabled: false,
        },
      })
    if (path.endsWith("/oidc/identities/link/complete")) {
      expect(new URL(route.request().url()).origin).toBe(
        new URL(page.url()).origin,
      )
      completed++
      expect(route.request().headers().authorization).toBe(
        "Bearer local-session",
      )
      expect(route.request().postDataJSON()).toEqual({ code: "link-proof" })
      linked = true
      return route.fulfill({ json: { id: "identity-1" } })
    }
    if (path.endsWith("/oidc/identities"))
      return route.fulfill({
        json: {
          identities: [
            {
              id: "identity-1",
              issuer: "https://identity.example",
              email: linked ? "linked@example.com" : "provider@example.com",
              email_verified: true,
              created_at: "2026-11-01T00:00:00Z",
              last_used_at: null,
              can_unlink: canUnlink,
            },
          ],
          providers: [{ slug: "authentik", button_text: "Authentik" }],
        },
      })
    if (path.endsWith("/oidc/authentik/link")) {
      expect(new URL(route.request().url()).origin).toBe(
        new URL(page.url()).origin,
      )
      expect(route.request().method()).toBe("POST")
      expect(route.request().headers().authorization).toBe(
        "Bearer local-session",
      )
      return route.fulfill({
        json: { authorization_url: "https://identity.example/authorize" },
      })
    }
    if (path.endsWith("/oidc/identities/identity-1")) {
      expect(route.request().method()).toBe("DELETE")
      return route.fulfill({ json: { current_session_revoked: true } })
    }
    return mockApiFallback(route)
  })
  return () => completed
}

test("shows own links and protects the last login method", async ({ page }) => {
  await mockIdentities(page, false)
  await page.goto("/settings?tab=oidc")
  await expect(
    page.getByRole("heading", { name: "Linked OIDC accounts" }),
  ).toBeVisible()
  await expect(page.getByText("Your last usable login method.")).toBeVisible()
  await expect(
    page.getByRole("button", { name: "Unlink", exact: true }),
  ).toBeDisabled()
  await page
    .getByRole("button", { name: "Link Authentik", exact: true })
    .click()
  await expect(page).toHaveURL("https://identity.example/authorize")
})

test("confirms linking once with the local session and removes the proof fragment", async ({
  page,
}) => {
  const completed = await mockIdentities(page)
  await page.goto("/settings?tab=oidc#oidc_link=link-proof")
  await expect(
    page.getByText("OIDC account linked.", { exact: true }),
  ).toBeVisible()
  await expect(page).toHaveURL(/\/settings\?tab=oidc$/)
  await expect(
    page.getByText("linked@example.com", { exact: false }),
  ).toBeVisible()
  expect(completed()).toBe(1)
})

test("unlinking the current identity clears the local session", async ({
  page,
}) => {
  await mockIdentities(page)
  await page.goto("/settings?tab=oidc")
  await page.getByRole("button", { name: "Unlink", exact: true }).click()
  await acceptConfirm(page, "Unlink this account?", "Unlink")
  await expect(page).toHaveURL(/\/login$/)
  expect(
    await page.evaluate(() => localStorage.getItem("access_token")),
  ).toBeNull()
})
